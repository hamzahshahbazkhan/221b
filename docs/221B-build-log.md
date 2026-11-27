# 221B Homelab Build Journal

This is the human record of how the 221B homelab was built: what we did, why
we did it, what broke, how it was fixed, and what remains unfinished.

Never put passwords, API tokens, Telegram tokens, private keys, or the real
contents of `.env` in this document.

## The goal

The goal is a private, reproducible homelab that can be operated from a phone
or another laptop without turning the machine into an uncontrolled remote
shell.

```text
Phone ── Telegram ───────┐
                         │
Other laptop ─ Tailscale ├── Watson control plane ── Docker Compose
                         │             │
                         │             └── SQLite audit log
                         └── private admin interfaces
```

The system should be rebuildable from the repository, documented environment
variables, and tested recovery steps—not from memory or undocumented commands.

## Current state

The running Compose stacks are Nextcloud, Immich, Memos, Kavita, Ollama with
Open WebUI, and the monitoring stack (Prometheus, Grafana, Homepage, blackbox,
cAdvisor, and node-exporter).

Watson currently consists of:

- `watsond`: FastAPI control daemon on `127.0.0.1:8765`.
- `watson`: command-line client.
- `watsonbot`: Telegram control bot.
- `researchbot`: Telegram research-job bot.
- `alertsbot`: read-only Grafana alert bot.
- `research-worker`: OpenCode research worker with per-job Git worktrees.
- SQLite audit and job databases under the configured data paths.
- systemd units for the daemon, bots, and worker.

The control bot can check health, list stacks, restart an allowlisted stack,
show disk usage, and read the audit log. It cannot execute arbitrary shell
commands. Backup and restore are still deferred.

## Timeline and lessons

### Homelab applications

The core Compose stacks were brought up and checked one at a time. Nextcloud,
Immich, Memos, and Kavita were tested in the browser, and persistence was
checked by restarting the stacks.

The existing external Docker network `221b-net` was reused. It did not need to
be recreated just because another Compose file referenced it. The important
rule is that the network is declared external and has the exact name
`221b-net`.

The Makefile was improved to discover Compose files, validate them, start and
stop stacks, show containers, and display logs. Its current `restart` target
restarts only the selected stack through `STACK`; a safe all-stack restart is
still a TODO.

### Local AI stack

Ollama and Open WebUI live together in `modules/local_ai`, separate from the
core application stacks. They use the external `221b-net` network and persist
their data under the configured data root.

An early YAML file failed with:

```text
go-yaml load error ... mapping values are not allowed in this context
```

The cause was malformed YAML indentation/content. The fix was to validate the
exact file with:

```bash
docker compose --env-file .env \
  -f modules/local_ai/docker-compose.yml config --quiet
```

The direct Ollama API was tested with a simple arithmetic prompt and returned
the correct answer. Open WebUI initially attempted tools for simple
questions, so tools, web search, code interpreter, and agent features were
disabled for the basic local model profile.

### Documentation and reproducibility

The HTML guide had gaps: examples did not always match the actual Compose
files, some commands lacked verification, and future architecture was mixed
with installed functionality.

The guide was updated with exact commands, expected results, persistence
checks, the canonical Immich layout, the local AI location, the worktree
workflow, systemd installation, a current-v1 checkpoint, and a Tailscale
Serve TODO.

The two HTML copies are kept identical:

```bash
cmp -s homelab-guide.html docs/221B-guide.html
```

### Git worktrees and OpenCode

`/srv/221B` is the homelab configuration repository. It is not the coding
repository for every future project. Actual projects live under
`/home/dpr/Projects`.

The example project was `/home/dpr/Projects/temp_books`. Its isolated worktree
was `/srv/221B/worktrees/temp_books-smoke`.

The source repository owner creates the worktree. It is then handed to
`watsonagent`; OpenCode does not get the Docker socket or sudo access.

Problems encountered:

1. `watsonagent` could not traverse `/srv/221B/worktrees`; the directory was
   made traversable with `sudo chmod 755 /srv/221B/worktrees`.
2. Git worktree metadata belonged to the normal user. Narrow ACLs were added
   for the project metadata, and only the worktree was marked as a safe Git
   directory.
3. OpenCode's managed-service port `49374` was already occupied. The agent
   service was moved to `49375`.
4. `/srv/221B` had no commits, so it was not the right coding repository for
   the worktree test. A real project with existing commits was used instead.

The final read-only OpenCode test described the repository and confirmed its
commits and GitHub remote.

### Watson v1

Watson was intentionally reduced to a small control plane instead of starting
with four bots, Redis, OpenCode workers, deployment logic, and shutdown
controls all at once.

Current API:

```text
GET  /health
GET  /services                 authenticated
GET  /audit                    authenticated
POST /services/{name}/start    authenticated
POST /services/{name}/stop     authenticated
POST /services/{name}/restart  authenticated
```

Only these stack names are accepted:

```text
nextcloud
immich
memos
kavita
local_ai
```

The daemon initially constructed Docker Compose commands from a fixed stack
map. It now reads the same allowlist from `deploy/manifest.yaml`. It never
accepts a shell string, arbitrary path, or arbitrary Compose file from a
request.

### Authentication and audit logging

The health endpoint is available to localhost monitoring. Control endpoints
require a configured bearer token. The original shared `WATSON_API_TOKEN` was
later replaced by separate CLI and Telegram tokens; the old token is rejected.

The audit database records successful actions and failed authentication
attempts. It uses SQLite WAL mode and a busy timeout for normal concurrent
reads.

Secrets live in `/srv/221B/.env`, which is Git-ignored and mode `600`. The
repository contains only `.env.example` placeholders.

The Telegram bot also checks `TELEGRAM_ALLOWED_USER_IDS`. A bot token alone is
not treated as permission to operate the homelab.

One Telegram token was accidentally pasted into the conversation during setup.
It was treated as compromised, revoked with BotFather, and replaced. Tokens
must never be pasted into chat, documentation, screenshots, or Git.

### systemd persistence

Manual foreground processes were insufficient because they stop when the
terminal closes or after a reboot. Checked-in units were added under:

```text
deploy/systemd/watsond.service
deploy/systemd/watsonbot.service
```

They start after Docker and the network, restart after failure, load
`/srv/221B/.env`, run as `dpr`, keep the daemon on localhost, and restrict the
bot from accessing home directories.

The first systemd version failed on `/services` with:

```text
WARNING: ... /home/dpr/.docker/config.json: permission denied
unknown flag: --env-file
```

The cause was `ProtectHome=true`, which prevented discovery of Docker Compose's
per-user plugin/configuration. The daemon unit was changed to
`ProtectHome=read-only`. After reinstalling the unit and restarting it,
Telegram `/services` worked.

## Reproducible change procedure

Every future change follows this sequence:

1. Identify the checked-in source file that should change.
2. Make the smallest change necessary.
3. Update `.env.example` for new settings, without real secrets.
4. Update the human guide or this journal.
5. Run syntax, configuration, and focused behavior checks.
6. Commit the change with a meaningful message.
7. Reinstall generated/systemd artifacts from the committed files.
8. Restart only the affected service.
9. Verify the live result.
10. Record unexpected failures and fixes here.

Useful checks:

```bash
cd /srv/221B
make validate
git diff --check
.venv/bin/python -m compileall -q apps
systemctl --no-pager --full status watsond.service watsonbot.service
curl -fsS http://127.0.0.1:8765/health
```

For systemd changes:

```bash
sudo install -m 644 deploy/systemd/watsond.service \
  /etc/systemd/system/watsond.service
sudo systemctl daemon-reload
sudo systemctl restart watsond.service
```

## Current architecture decision

Watson stays bound to localhost. Telegram works because the bot polls Telegram
outbound from the homelab. The API remains bound to localhost and is not
directly reachable on the LAN. Tailscale Serve provides the private remote
entry point for approved devices in the tailnet.

The planned remote CLI design is:

```text
Remote laptop → Tailscale Serve → 127.0.0.1:8765 → watsond
```

Tailscale Serve is preferred over binding Watson to `0.0.0.0`. Tailscale
Funnel must not be used because it would make the control plane public.

### Reproducible Tailscale Serve runbook

Run on the 221B host:

```bash
tailscale status
tailscale serve status
sudo tailscale serve --bg 8765
tailscale serve status
```

The final status should show an HTTPS Serve hostname forwarding to
`http://127.0.0.1:8765`. If Tailscale requests HTTPS consent, open its displayed
URL and approve it. Do not use `tailscale funnel`.

Verify locally and remotely:

```bash
curl -fsS http://127.0.0.1:8765/health
curl -fsS https://<serve-hostname>/health  # from another tailnet device
```

Both responses should contain `"status":"ok"`. On a remote machine, set
`WATSOND_URL` to the Serve HTTPS hostname and use the CLI token, then run
`watson health`. A `401` means the token is missing or incorrect; connection
refused usually means `watsond.service` is stopped; a missing hostname or
certificate means Serve/HTTPS consent is incomplete.

To turn it off:

```bash
sudo tailscale serve off
tailscale serve status
```

## Known gaps

### Backups and restore testing

There is currently no second backup destination. This is knowingly postponed
until another disk or machine is available.

Future backups must include the repository, `.env`, application data,
databases, uploads, and Watson's SQLite database. Docker images and containers
can be recreated. A restore test must open or use restored data, not merely
confirm that a copy exists.

### Watson hardening still planned

- Separate tokens for CLI and Telegram clients.
- Render Telegram responses as concise human-readable summaries instead of raw JSON.
- Design a separate personal-assistant bot with local/hosted model switching,
  private personal knowledge, useful commands, and explicit approval boundaries.
- Tailscale Serve for private remote CLI use: configured and documented; remote
  CLI verification remains to be performed.
- Automated tests and a `make test` target.
- Explicit confirmation for stop actions.
- Monitoring for disk, Docker, Watson, and application health.
- Alert delivery through Telegram.
- More complete post-action health verification and concurrency controls.

### Deliberately postponed

- Four separate Telegram roles.
- Research and build job queues.
- OpenCode automation through Watson.
- Automatic branch/PR workflows.
- App deployment automation.
- Host shutdown/reboot commands.
- Public access through Cloudflare or another tunnel.

These are postponed because a reliable, recoverable control plane is more
important than adding power quickly.

## Commit history

Watson was built in small commits:

```text
6abc7d9 Add watsond health service
e311591 Add allowlisted service control
b2cdcad Add
e289992 Add watson command line client
de12d7d Add Telegram control bot
f5bfe56 Harden Watson control plane
a7552d0 Add persistent Watson systemd services
ae7f3bd Fix systemd Docker Compose access
```

The exact IDs may change if history is rebased, but the principle does not:
each working capability should be independently understandable and
reproducible.

## Public baseline and manifest (2026-10-27)

The public repository was initialized from a sanitized snapshot rather than the
private working history. The old HTML drafts, `chat.md`, runtime data,
worktrees, and local environment file are excluded from the public tree.

The new history is intentionally small and grouped by capability:

```text
chore(repo): establish public baseline and secret hygiene
feat(stacks): track core and local AI Compose stacks
feat(control): import Watson under control/
docs: add architecture, build guide, and build log
feat(control): drive the stack allowlist from the deploy manifest
feat(deploy): add bootstrap, preflight, health, and 221b unit
docs: reconcile the public docs with the manifest-driven setup
```

What changed:

- all five Compose stacks are tracked, including Nextcloud and local AI
- Watson moved from `apps/` to `control/`; `apps/` is reserved for deployable apps
- `deploy/manifest.yaml` is now the stack allowlist for `watsond`, `make`, and
  health checks
- `make bootstrap`, `make doctor`, `make validate`, `make health`, and
  `make restart-all` are the supported operator entry points
- `deploy/systemd/221b.service` is checked in
- `LICENSE`, `SECURITY.md`, and sanitized Markdown documentation are present
- public history contains no internal addresses, secrets, or legacy drafts

The running host still has the v1 systemd units installed. They keep working
through temporary compatibility symlinks under `apps/` until the units in
`deploy/systemd/` are reinstalled. This is documented in
`deploy/systemd/README.md`.


## Watson safety (2026-10-27)

- CLI and Telegram client timeouts increased to 120 seconds so they outlast the
  daemon's 60-second Compose timeout plus the 45-second state check.
- Telegram stop is now two-step: `/service stop <name>` creates a 60-second
  pending request, and `/confirm stop <name>` executes it.
- The daemon and clients require their own configured tokens. The old shared
  `WATSON_API_TOKEN` fallback is rejected.
- `/docs`, `/redoc`, and `/openapi.json` are disabled.
- The audit database is created and repaired to mode `600`; the systemd units
  use `UMask=0077`.
- The test suite covers the manifest, strict tokens, disabled OpenAPI, and the
  Telegram token requirement: 17 tests passing.

These changes are committed but not live until `watsond.service` and
`watsonbot.service` are restarted from the reviewed units.

## Continuous integration (2026-10-27)

`.github/workflows/ci.yml` runs on pushes and pull requests. It installs the
control-plane dependencies, compiles the Python tree, runs the unit tests,
validates the deploy manifest, and parses every Compose file with a temporary
non-secret `.env`. The first remote run is pending a GitHub remote.

## Observability (2026-10-27)

- `/health` now reports the version and uptime.
- `/version` reports build metadata and the manifest stack count.
- `/metrics` is bearer-protected and exposes a small Prometheus-compatible set.
- `watsond` uses `control/watsond/logging.json` so journal entries are
  single-line JSON.
- Every Compose service now has a bounded `json-file` log configuration.
- `deploy/systemd/journald-221b.conf` caps the journal at 500 MB and 30 days.
- `make disk` reports filesystem, journal, Docker, and data-directory usage
  without deleting anything.
- The test suite now has 20 tests, including the JSON formatter and metrics.

The journald drop-in is not installed on the live host yet. Current journal
usage is about 3.9 GB; install the drop-in and vacuum when convenient. Compose
log limits apply when containers are next recreated. The new `/version` and
`/metrics` endpoints and JSON logging require reinstalling and restarting
`watsond.service`.

## Single-file CLI (2026-10-27)

- The CLI is one stdlib-only file: `control/watson/cli.py`.
- Copy it to `~/.local/bin/watson` on any client; no package install.
- No package metadata or install step is needed.
- CI syntax-checks the script directly.
- No new daemon, service, API, or packaging pipeline was added.

## Remote CLI runbook (2026-10-27)

- Documented the laptop flow from a tailnet check through a copied client.
- Added the `PATH` check, token setup, persistent env-file option, and
  troubleshooting for the common failure modes.
- The runbook remains public-safe: it uses placeholders for the Serve hostname
  and server address.
- No client code, service, or dependency was added.

## Working agreement (2026-10-27)

- Added `AGENTS.md` as the repository's working agreement for coding agents and
  contributors.
- Made reproducible documentation part of the definition of done.
- Captured the non-negotiables: private-by-default access, no secrets or real
  internal names, least privilege, manifest as source of truth, and small
  scoped changes.
- Added a standard runbook shape and a pre-completion checklist.

## Boot-order port binding (2026-11-20)

- Found the stacks unreachable: `make health` was 0/6 even though the
  containers reported "Up". `immich_server` was stuck in `Created`.
- Root cause: `221b.service` ran `make up` after `tailscaled.service` was
  active but before the Tailscale IPv4 address was assigned to `tailscale0`.
  Docker returned `cannot assign requested address` when binding the published
  port. The `set -e` loop then left the remaining stacks running without a
  network endpoint.
- `make up` now waits up to 120 seconds for the `.env` `TAILSCALE_IP` to
  appear on a local interface before starting any stack.
- Added `make repair` to force-recreate every stack when containers are
  already running but detached. A plain restart does not reattach them.
- Verified: `make health` 6/6, `make doctor` clean, `make test` 20 tests.
- Remaining gap: the wait covers boot. A Docker daemon restart while Tailscale
  is down can still detach live containers; use `make repair` in that case.

## Disk status and dynamic service names (2026-11-22)

- Added `GET /system/disk` in `control/watsond/app/system.py`. It reports
  filesystem usage for `/` and `DATA_ROOT` from `shutil.disk_usage`, and Docker
  usage from one `docker system df` call cached for 60 seconds. A Docker
  failure returns `available: false` with HTTP 200 so a broken daemon does not
  hide filesystem numbers.
- Duplicate filesystems are skipped by device id, so a future bind mount of the
  data root onto the root filesystem does not print twice.
- Added `watson disk` (JSON, like every other subcommand) and Telegram `/disk`
  (two-line summary). Both use the same token as the rest of the API.
- Removed the hardcoded stack names from `control/watson/cli.py` and
  `control/watsonbot/bot.py`. Unknown names now reach the daemon and return
  `404 unknown service`, which keeps `deploy/manifest.yaml` the only authority.
- Tests: 20 to 34. New coverage for the disk payload, caching, Docker failure,
  bot formatting, and a guard that fails if a stack name is pasted back into
  the CLI or bot.
- Verified: `make test` 34, `make doctor` 34 passed, `make health` 6/6,
  `/system/disk` 401 without a token and 200 with one, and
  `watson service restart bogus` returns HTTP 404.

## Audit database moved outside the repository (2026-11-22)

- The host `.env` set `WATSON_DB_PATH=/srv/221B/data/watsond.db`, inside the
  checkout, while `.env.example` documented `/srv/221B-data/watsond/`. The
  daemon had been writing 139 audit rows into the repository the whole time.
  The database is gitignored, so nothing leaked, but a fresh clone would have
  silently started an empty audit log.
- Migrated the database to `/srv/221B-data/watsond/watsond.db` with `watsond`
  stopped, updated `.env`, and confirmed all 139 rows and the newest event
  survived.
- `audit.py` now derives its fallback path from `DATA_ROOT` instead of a
  hardcoded repository path, so the mistake cannot return.
- Removed the unused `scripts/ollama-smoke.sh`.
- `deploy/systemd/watsond.service` no longer grants write access to
  `/srv/221B/data`. The installed unit still lists it, so that empty directory
  must remain until the unit is reinstalled; a missing path fails the unit with
  `226/NAMESPACE`.

## Telegram bot can die silently (2026-11-22)

- `watsonbot` stopped after a transient DNS failure (`Temporary failure in
  name resolution`) and reported `ExecMainStatus=0`. Because the unit used
  `Restart=on-failure`, a clean exit did not restart it: phone control was
  dead for several minutes with no visible signal.
- Changed the unit to `Restart=always`. The bot now comes back after any
  exit, including a clean one.
- The installed unit still says `on-failure` until it is reinstalled.

## Job queue and role-scoped tokens (2026-11-22)

- Added `control/watsond/app/jobs.py`: one SQLite table for research and build
  work, WAL, `busy_timeout`, atomic claim via `BEGIN IMMEDIATE`, and stale
  requeue after 30 minutes.
- Added `/jobs`, `/jobs/{id}`, `/jobs/{id}/claim`, `/jobs/{id}/progress`,
  `/jobs/{id}/result`, and `/jobs/{id}/ack`. No `/docs` or `/openapi.json`.
- Tokens are now role-scoped: `WATSON_RESEARCH_TOKEN` and
  `WATSON_WORKER_TOKEN` join the CLI and Telegram tokens. A token used against
  the wrong endpoint returns 403 instead of acting.
- Added `watson research`, `watson jobs`, and `watson job --wait`.
- `make doctor` now checks for all four tokens and that they differ.
- Verified live: enqueue, claim, progress, result, acknowledge, 403 for a
  research token on claim, 400 for an unknown kind. Tests 36 to 55.

## Research pipeline works end to end (2026-11-22)

- A shallow job went from Telegram-style enqueue to a committed article in
  2 minutes 44 seconds: queue, OpenCode agent, validation, index regeneration,
  git commit.
- Validator passed the note on the first submission after the fixes below.
- Four harness bugs were found by running it for real, none in the agent:
  - `PWD` decided the workspace, so every run explored `/srv/221B` instead of
    the site repo. The worker now sets `PWD` explicitly.
  - `steps: 40` cut the agent off after it had written both files; raised to 80,
    and the validator now decides instead of the exit code.
  - `git status --porcelain` collapses a new directory to `content/computing/`,
    which looked like a path escape. Now uses `-uall`.
  - A failed run deleted its own draft. Drafts are copied to
    `/srv/221B-data/research/<job-id>/content/` before cleanup.
- Web search is unavailable: no provider key is configured, so the tool fails
  and the agent guesses URLs. Wikipedia's API works; DuckDuckGo returns a bot
  challenge. Wiring a search provider is the next quality gain.
- Per-level timeouts: shallow 420 s, deep 900 s, verydeep 1800 s.
- Tests: 82.

## Host lifecycle CLI and configurable autostart (2026-11-25)

- Added `bin/221b`: status, up, down, restart, repair, logs, health, doctor,
  disk, config, boot, tailscale, serve, install-units, setup, version, help.
  Bash, `set -euo pipefail`, `--dry-run` and `--json`, per-command help.
- Added `deploy/autostart.conf` with repository defaults. Effective config is
  layered: repo → `/etc/221b` → `~/.config/221b` → `HOMELAB_<KEY>`. The
  `HOMELAB_` prefix is deliberate: Bash cannot read variables whose names begin
  with a digit, so `221B_...` was not usable.
- `BOOT_MODE` selects the mechanism: `script` (one `221b.service` runs
  `221b boot`, every other unit disabled) or `systemd` (native enablement,
  `221b.service` handles stacks only). Default is `script`.
- Stacks now interpolate `restart: ${RESTART_POLICY:-no}`; the default is `no`,
  so nothing restarts unless asked. Applied live with `221b up --force`.
- `221b down` never stops Tailscale; `221b tailscale off` is a separate,
  confirmed command, because stopping it ends remote access.
- Documented in `docs/lifecycle.md`, linked from the guide, README, and docs
  index. Shell tests in `tests/test_221b.sh` run as part of `make test`.
- Verified: `221b status` (5/5 stacks, 6/6 health, control up), `221b up --force`
  recreated all containers with `restart=no`, shell suite passes, 82 unit tests
  pass.
- Remaining: `sudo 221b install-units` and `sudo 221b config apply` to switch
  systemd to the new model; until then the old unit enablement remains and
  `221b status` reports it as drift.

## Monitoring stack (2026-11-25)

- Added `modules/monitoring`: node-exporter, blackbox-exporter, Prometheus,
  Grafana, Homepage. Uptime Kuma and Alertmanager are deliberately not used.
- Prometheus and Grafana run on the host network, bound to loopback and to the
  Tailscale address respectively. Prometheus must reach `watsond` on
  `127.0.0.1:8765`, which a bridged container cannot do; a bridge-network
  attempt failed with `connection refused` and was replaced by host networking.
- Added `WATSON_METRICS_TOKEN` as a `metrics` role token; Prometheus reads it
  from `/srv/221B-data/monitoring/config/watsond.token` (600, rendered).
- Alerts are Grafana-managed rules delivered by the `@alert_watson_bot` bot.
  Six rules: endpoint down, target down, watsond down, disk 10%, disk 5%,
  memory 512 MB.
- Homepage runs from a writable copy under `DATA_ROOT` because it writes logs
  into its config directory.
- Config gained `PROM_RETENTION_DAYS`, `PROM_RETENTION_SIZE`,
  `PROM_SCRAPE_SECONDS`, `ALERTS_ENABLED`, `ALERTS_REPEAT_HOURS`; the defaults
  file was renamed to `deploy/config.conf`.
- Verified: `make health` 9/9, every Prometheus target up, both dashboards
  provisioned, six rules inactive, contact point loaded.
- Remaining: the alerts bot needs `/start` before it can deliver, and the
  endpoint-down path should be exercised once by stopping a low-impact stack.

## Grafana unreachable: tailnet firewall zone (2026-11-25)

- Symptom: every stack was reachable from another laptop, Grafana was not,
  with "no route to host". Grafana's log showed no request at all.
- Cause: `firewalld` is active and `tailscale0` had no zone, so it fell back to
  `public`, which allows only `ssh` and `dhcpv6-client`. Unmatched packets are
  rejected with `admin-prohibited`. Docker-published services escape this
  because their traffic is DNAT-ed into the container network and bypasses the
  host INPUT chain; Grafana and Prometheus run on the host network, so they do
  not.
- Fix: an explicit tailnet zone with `ssh`, `3000/tcp` (Grafana) and `443/tcp`
  (Serve). The LAN stays on `public` with SSH only.
- Added `221b firewall show|check|apply` and four `make doctor` checks, so a
  missing zone or a closed port fails loudly instead of silently.
- Verified the command output and dry-run; applying the zone needs root and is
  the operator's step.

## Per-container metrics with cAdvisor (2026-11-25)

- Added `cadvisor` to the monitoring stack: unprivileged, containerd socket
  mounted read-only, 128 MB limit, listening on `127.0.0.1:8081`.
- Docker 29 uses the containerd snapshotter, so cAdvisor's Docker layer lookup
  fails (`/var/lib/docker/image/overlayfs/layerdb` does not exist). It now runs
  with `--containerd=/run/containerd/containerd.sock --containerd-namespace=moby`
  and sees all 16 containers.
- Compose labels are not propagated through containerd, so the `name` label is
  the container ID. Panels derive a short service name from the image tag with
  `label_replace(..., ".*/([^/:]+):.*")`.
- Homelab overview grew to 47 panels with a Containers row: CPU, memory,
  restarts in the last hour, running count, and OOM events.

## Alert rules were firing on NoData (2026-11-25)

- Symptom: three `DatasourceNoData` alerts active for over an hour while every
  rule reported `inactive`, and the alerts bot's `/status` showed them.
- Cause: the PromQL expressions used comparisons (`avail/size < 0.10`,
  `MemAvailable < 512Mi`). PromQL filters series on a false comparison, so a
  healthy system returns an empty result. Grafana treats that as NoData and
  fires `DatasourceNoData`.
- The three liveness rules had the opposite bug: `probe_success < 0`, `up < 0`
  and `watsond_up < 0` can never be true, so they could never fire.
- Fixed: every rule returns a plain number, thresholds live in the rule
  condition (`< 1` for liveness, `> 90`/`> 95` for disk, `< 512Mi` for memory),
  and `noDataState` is `OK`.
- Grafana reads alerting provisioning only at startup, so a restart is required
  after editing `rules.yml`; dashboard provisioning reloads on its own.
- Verified: rules reloaded, stale alerts cleared to zero, `/status` returns
  "Nothing firing".

## Homepage redesign (2026-11-25)

- Reworked the Homepage into four groups: Services, Control, Bots, Bookmarks.
  Control now links to the three Grafana dashboards individually, so the page is
  a front door rather than a duplicate of the metrics.
- Added `widgets.yaml` with a clock and DuckDuckGo search, and `custom.css` for
  the visual layer: teal-accented gradient background, frosted cards, hover
  lift, glowing status dots, calmer typography.
- Homepage now runs as `PUID:PGID`; as root it rewrote its own config directory
  and blocked the render step. The mounted directory is owned by the same user.
- `221b render-monitoring` now copies every file from the Homepage directory,
  not just `*.yaml`, so CSS and future assets land in the container.
- Verified: config API returns four groups and datetime+search widgets,
  custom.css is linked, no container errors, health 9/9.

## Homepage redesign reverted (2026-11-25)

- The teal/glass redesign, extra dashboard links, and clock/search widgets were
  reverted at the operator's request: the result looked worse than the previous
  layout.
- Restored `settings.yaml` and `services.yaml` from before the redesign
  (three groups: Services, Control, Bots; zinc, `cardBlur: sm`). Removed
  `custom.css` and `widgets.yaml`.
- Kept two non-visual fixes from that change: Homepage runs as `PUID:PGID`
  instead of root, and the render step copies every file from the configuration
  directory rather than only `*.yaml`.

## Homepage: blacker surfaces and social links (2026-11-25)

- Switched the palette from zinc to neutral and added a minimal `custom.css`
  that sets the page and card surfaces to pure black. No gradients, no hover
  effects, no layout changes.
- Added an "Elsewhere" group: GitHub (hamzahshahbazkhan) and X
  (x.com/straytjacket).
- Note: Homepage serves the stylesheet at `/api/config/custom.css`, not
  `/custom.css`; the page links the former.

## Lifecycle fixes after the first reboot (2026-11-26)

- The first reboot failed with `missing key: BOOT_MODE`: `/usr/local/bin/221b`
  was a copy installed before `deploy/autostart.conf` was renamed to
  `deploy/config.conf`. The unit now runs `/srv/221B/bin/221b` directly and
  `install-units` creates a symlink instead of copying.
- `221b up` now always starts the control plane; `AUTOSTART_CONTROL_PLANE` is a
  boot-only policy. `up` and `boot` share `up_stacks()` so the stack logic has
  one implementation.
- Added `221b config init`; `install-units` calls it, and the host file now
  exists at `~/.config/221b/config.conf`.
- `tailscale_address` tolerates a missing `tailscale0`, so `221b status` reports
  the state instead of exiting silently under `pipefail`.
- Verified: `221b up` reports 6/6 stacks, control up, 9/9 health; shell suite
  passes with new assertions for control-plane start and config init.

## Watson route authorization by role (2026-11-26)

- Fixed the service-control authorization gap: service status/actions, disk and
  audit now require CLI or control-Telegram roles; Prometheus `/metrics` only
  accepts the metrics role.
- Research jobs are limited to CLI/research clients. Research tokens can see
  only research jobs; build-job API submissions are rejected until a separate
  build worker/token policy exists. Worker claim/requeue/progress/result are
  restricted to research jobs.
- Valid-but-wrong-role requests return 403 and record an
  `authorization_denied` audit event; unknown tokens still return 401.
- Added HTTP-level route tests (not only helper tests) for allow/deny behavior,
  stop confirmation ordering, job role filtering and metrics scope.
- Verified: `make test` 102 tests pass, Compose validation passes, `make doctor`
  41 passed/0 failed/0 warnings. Live service restart/endpoint check remains to
  be recorded after deployment.

## Research worker job isolation (2026-11-26)

- Kept the existing `dpr` service, `.env`, `RESEARCH_REPO`, OpenCode login,
  and Git credentials. No additional user, deploy key, clone, or environment
  renderer is required.
- The worker refuses a dirty base checkout, creates a detached worktree per job
  under `${DATA_ROOT}/research/worktrees/<job-id>`, and stages only the validated
  article, metadata, and generated indexes. Failed drafts are archived by job;
  failed pushes retain their worktree.
- The systemd worker is the supported singleton. OpenCode does not inherit
  Watson, Telegram, Grafana, or database credentials; the configured
  search-provider key remains available for web research. Git uses the existing
  `dpr` identity.
- Tests cover local-remote publishing, per-job isolation, exact staging, safe job
  IDs, draft preservation, symlink rejection, and agent environment filtering.
- The alerts bot now requires its Viewer-scoped Grafana service-account token;
  the administrator-password fallback was removed.
- Verified: `make test` 108 tests pass, `make validate` passes, `make health`
  9/9, and systemd unit verification passes. `make doctor` reports 40 passed,
  1 failed: SSH is closed in the Tailscale firewall zone. No firewall change
  was made. Live units remain on the existing `dpr` / `.env` setup; no host
  migration, account creation, or deploy-key setup was performed.
- Credential rotation was handled separately as Phase 1A; no replacement value
  was requested, generated, or recorded here.

## Deployment and research verification (2026-11-27)

- Restarted `research-worker` and `alertsbot`; installed unit fragments match the
  tracked units, and both services are active with `User=dpr`.
- `e68df3c5` (`why is rath tilted`, a prompt typo) finished `done` after the
  420-second timeout; the validator passed and the worker published commit
  `13b0d5a`.
- `f7be1292` (`why is earth tilted`) finished `done` in about two minutes and
  published commit `b8e6cb7`.
- Both published URLs returned HTTP 200.
- Both job worktrees were removed; the research base checkout was clean.
- Each commit contains only the article, metadata, and generated indexes.
- No new worker traceback after the restart; health 9/9 and doctor 41/0.
- The first job's timeout and the “rath” typo remain content/reliability notes,
  not deployment failures.

## Phase 2 maintenance cleanup (2026-11-27)

- Removed a duplicate job-queue test, unused `jobs.init()`, and unused manifest
  fields (`host`, `version`, empty `apps`, repeated `kind`).
- Removed the unused `CLOUDFLARE_TUNNEL_TOKEN` example until public-edge work
  begins.
- Consolidated manifest validation in `control/watsond/app/manifest.py`; the CLI
  wrapper now calls the same validator.
- Fixed SQLite connection lifecycle in the job store. The test suite passes with
  `ResourceWarning` treated as an error.
- Added `tests/test_221b.sh` to CI so lifecycle CLI tests run alongside Python
  tests.
- Reconciled README, architecture, guide, lifecycle, and component READMEs with
  the live monitoring and research setup.
- Verified: 110 Python tests pass, `make validate` passes, `make doctor` reports
  41 passed/0 failed/0 warnings, and `make health` reports 9/9.
- Live note: `watsond` still needs a restart to load the Phase 2 Python changes;
  no live data, credentials, backup configuration, or service ownership changed.
