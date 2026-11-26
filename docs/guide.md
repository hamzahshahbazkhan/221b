# 221B Homelab — Build & Operations Guide

**Status:** canonical guide — current v1 plus the target end-to-end build  
**Last updated:** 2026-11-26
**Replaces:** the legacy `homelab-guide.html` and `docs/221B-guide.html`  
**Companion:** [Architecture](architecture.md) · [Lifecycle](lifecycle.md) · [Build Log](221B-build-log.md)

> This guide is written to be followed on a clean host as well as used day to day.  
> Commands use placeholders. Never paste real tokens into documentation, chat, screenshots, or Git.

**Legend:** ✅ available now · 🚧 next chunk · 💡 later

---

## 1. What you are building

A single-node, Tailscale-first homelab with:

- **Core services:** Nextcloud, Immich, Memos, Kavita
- **Local AI:** Ollama + Open WebUI
- **Control plane:** `watsond`, `watson` CLI, Telegram control bot
- **App platform:** manifest, template, port registry, custom apps
- **Homepage:** one dashboard for every service
- **AI assistant:** local LLM + private knowledge base + Telegram chat
- **Voice:** Telegram voice notes, later service-control intents
- **Observability:** metrics, dashboards, uptime checks, alerts
- **Recovery:** rebuild from repo; restic backups and restore drill
- **Public edge:** Cloudflare Tunnel + Caddy for selected apps only

### Non-negotiable rules

1. No secrets in Git.
2. No public admin interfaces.
3. No Tailscale Funnel.
4. No Docker socket in apps.
5. No arbitrary shell from Telegram or HTTP.
6. No public edge before a successful restore drill.
7. No `docker compose down -v` unless you explicitly intend to destroy data.

---

## 2. Prerequisites

| Requirement | Notes |
|---|---|
| Arch Linux (or similar) | Commands assume systemd and pacman |
| Docker + Compose | `docker compose version` should work |
| Tailscale | Host joined to the tailnet; `tailscale ip -4` returns an address |
| Python 3.12+ | Repository uses a local `.venv` |
| Git | Public repo plus private working copy |
| NVIDIA driver | For Ollama GPU use; verify `nvidia-smi` |
| 8 GB RAM minimum | This host is memory-constrained; watch swap |
| 476 GB disk minimum | Keep at least 20% free |
| Backup destination | Deferred; required before public edge |

Useful checks:

```bash
docker compose version
tailscale status
tailscale ip -4
nvidia-smi
free -h
df -h /
```

---

## 3. Repository layout

```text
/srv/221B/                 # code and configuration
/srv/221B-data/            # persistent runtime data
/srv/221B-worktrees/       # agent worktrees, outside the repo
/etc/221b/                 # root-owned service env files, mode 600
```

Inside the repo:

```text
core/          always-on third-party stacks
modules/       optional stacks
control/       Watson daemon, CLI, bot, shared code
apps/          your deployable apps
deploy/        manifest, systemd units, templates
scripts/       bootstrap, preflight, backup
docs/          architecture, guide, runbooks, ADRs
tests/         unit and integration tests
```

---

## 4. First-time bootstrap

### 4.1 Clone

```bash
sudo mkdir -p /srv
sudo chown "$USER":"$(id -gn)" /srv
git clone <REPO_URL> /srv/221B
cd /srv/221B
```

### 4.2 Create the environment file

```bash
cp .env.example .env
chmod 600 .env
```

Edit `.env` and set at least:

```dotenv
DATA_ROOT=/srv/221B-data
TAILSCALE_IP=<tailscale-ip>
TZ=<your-timezone>
PUID=<uid>
PGID=<gid>
NEXTCLOUD_ADMIN_PASSWORD=<long-random-password>
IMMICH_DB_PASSWORD=<long-random-password>
KAVITA_TOKEN_KEY=<long-random-secret>
WATSON_CLI_TOKEN=<long-random-secret>
WATSON_TELEGRAM_TOKEN=<different-long-random-secret>
WATSON_DB_PATH=/srv/221B-data/watsond/watsond.db
WATSOND_URL=http://127.0.0.1:8765
WATSON_TIMEOUT_SECONDS=120
TELEGRAM_BOT_TOKEN=<from-botfather>
TELEGRAM_ALLOWED_USER_IDS=<your-telegram-user-id>
```

Generate secrets with:

```bash
openssl rand -hex 32
```

Never reuse one secret for two purposes.

### 4.3 Create data directories, network, and virtualenv

```bash
make bootstrap
```

`make bootstrap` creates `.env` if needed, creates the data directories under
`DATA_ROOT`, creates the `221b-net` Docker network, creates `.venv`, installs
the Watson requirements, and validates `deploy/manifest.yaml`. If `.env` still
contains the example `TAILSCALE_IP`, it stops and asks you to edit it first.

### 4.4 Validate and start

```bash
make doctor
make validate
make up
make ps
make health
```

Expected: every Compose file parses, every stack starts, and every HTTP health
endpoint in the manifest responds. A container marked “Up” is not enough;
continue to the smoke tests.

---

## 5. Verify the core services

Set the IP once:

```bash
TAILSCALE_IP="$(tailscale ip -4)"
```

| Service | Check | Expected |
|---|---|---|
| Nextcloud | `curl -fsS "http://$TAILSCALE_IP:8080/status.php"` | JSON with `"installed":true` |
| Immich | `curl -fsS "http://$TAILSCALE_IP:2283/api/server/ping"` | `{"res":"pong"}` |
| Memos | `curl -fsS "http://$TAILSCALE_IP:5230/healthz"` | HTTP 200 |
| Kavita | `curl -fsS "http://$TAILSCALE_IP:5001/api/health"` | HTTP 200 |
| Ollama | `curl -fsS "http://$TAILSCALE_IP:11434/api/tags"` | model list |
| Open WebUI | `curl -fsS "http://$TAILSCALE_IP:11435/"` | HTTP 200 |

Manual tests that curl cannot prove:

1. Nextcloud: log in, upload a file, download it.
2. Immich: upload a photo and wait for the thumbnail.
3. Memos: create a note, restart the stack, confirm the note remains.
4. Kavita: open the library and a book.
5. Open WebUI: log in, send a simple prompt, confirm the model responds.

### Exposure check

```bash
ss -ltnp | grep -E ':(2283|5001|5230|8080|11434|11435)\b'
ss -ltnp | grep -E ':(80|443)\b' && echo 'STOP: unexpected public web port' || true
```

Only the intended Tailscale-bound ports should appear. Public 80/443 must not be open.

---

## 6. Watson control plane

### 6.1 Run locally first

```bash
cd /srv/221B
set -a
. ./.env
set +a
.venv/bin/uvicorn control.watsond.app.main:app \
  --host 127.0.0.1 --port 8765
```

In another terminal:

```bash
curl -fsS http://127.0.0.1:8765/health
curl -fsS -H "Authorization: Bearer $WATSON_CLI_TOKEN" \
  http://127.0.0.1:8765/services
curl -fsS -H "Authorization: Bearer $WATSON_CLI_TOKEN" \
  http://127.0.0.1:8765/audit
```

### 6.2 Install systemd units

```bash
sudo install -m 644 deploy/systemd/221b.service /etc/systemd/system/221b.service
sudo install -m 644 deploy/systemd/watsond.service /etc/systemd/system/watsond.service
sudo install -m 644 deploy/systemd/watsonbot.service /etc/systemd/system/watsonbot.service
sudo systemctl daemon-reload
sudo systemctl enable --now 221b.service
sudo systemctl enable --now watsond.service
sudo systemctl enable --now watsonbot.service
```

Verify:

```bash
systemctl --no-pager --full status 221b.service watsond.service watsonbot.service
curl -fsS http://127.0.0.1:8765/health
journalctl -u watsond.service -n 50 --no-pager
journalctl -u watsonbot.service -n 50 --no-pager
```

### 6.3 Tailscale Serve for remote CLI

`watsond` stays on localhost. Serve is the only remote entry point.

```bash
tailscale status
tailscale serve status
sudo tailscale serve --bg 8765
tailscale serve status
```

Expected status:

```text
https://<serve-hostname> (tailnet only)
|-- / proxy http://127.0.0.1:8765
```

Verify:

```bash
curl -fsS http://127.0.0.1:8765/health
curl -fsS https://<serve-hostname>/health
```

Both should return JSON with `"status":"ok"`. Do not use Funnel.

### 6.4 CLI from a laptop

`watson` is one stdlib-only Python file. It does not need a package install,
but the laptop must be on the same tailnet as the host. Install Tailscale for
the laptop's OS, sign in, then verify:

```bash
tailscale status
curl -fsS https://<serve-hostname>/health
```

The response must include `"status":"ok"`. If it does not, fix section 6.3
before continuing.

Copy the client. If the repository is on the laptop:

```bash
mkdir -p ~/.local/bin
install -m 755 control/watson/cli.py ~/.local/bin/watson
```

If the repository is only on the server:

```bash
mkdir -p ~/.local/bin
scp <server>:/srv/221B/control/watson/cli.py ~/.local/bin/watson
chmod +x ~/.local/bin/watson
```

Confirm the command is on `PATH`:

```bash
command -v watson
```

If that prints nothing, add `~/.local/bin` for the current shell:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

To keep it, add that line to the laptop's shell profile.

Configure the endpoint and token. The token is `WATSON_CLI_TOKEN` in the
server's `/srv/221B/.env`; read it there once and store it in a password
manager. Do not copy the whole `.env`, and do not use the Telegram token.

```bash
export WATSOND_URL='https://<serve-hostname>'
read -rsp 'Watson CLI token: ' WATSON_CLI_TOKEN; echo
export WATSON_CLI_TOKEN
```

For a persistent local setting, store the exports in a mode-600 file:

```bash
mkdir -p ~/.config/watson
chmod 700 ~/.config/watson
$EDITOR ~/.config/watson/env
chmod 600 ~/.config/watson/env
```

The file should contain:

```bash
export WATSOND_URL='https://<serve-hostname>'
export WATSON_CLI_TOKEN='the-value-from-the-server'
```

Load it when needed:

```bash
. ~/.config/watson/env
```

Use the client:

```bash
watson health
watson services
watson disk
watson audit --limit 10
watson service restart memos
watson research "how do I look ahead during F2L" --level deep --category hobby/cubing/f2l
watson jobs --limit 10
watson job 83079d89 --wait
```

Stopping requires explicit confirmation:

```bash
watson service stop memos --confirm
```

Run it directly from the repository without copying:

```bash
python control/watson/cli.py health
```

Troubleshooting:

- `command not found`: `~/.local/bin` is not on `PATH`.
- `cannot reach watsond`: check `tailscale status` on the laptop and
  `tailscale serve status` on the server.
- `401`: the token is wrong or belongs to another client. Use
  `WATSON_CLI_TOKEN`, not `WATSON_TELEGRAM_TOKEN`.
- Never expose `watsond` with Funnel or a public port.

### 6.5 Telegram control bot

1. Create a bot with BotFather.
2. Put the token in `.env` as `TELEGRAM_BOT_TOKEN`.
3. Put your numeric Telegram user ID in `TELEGRAM_ALLOWED_USER_IDS`.
4. Set a separate `WATSON_TELEGRAM_TOKEN`.
5. Restart:

```bash
sudo systemctl restart watsonbot.service
journalctl -u watsonbot.service -n 50 --no-pager
```

Commands:

```text
/health
/services
/disk
/service start <name>
/service stop <name>
/confirm stop <name>
/restart <name>
/audit [N]
```

`/service stop <name>` does not stop anything. It creates a 60-second pending
request; you must send `/confirm stop <name>` to execute it. A bot token is not
authorization. The bot rejects user IDs outside the allowlist.

The command list Telegram shows when you type `/` is registered by the bot at
startup from the `COMMANDS` table in `control/watsonbot/bot.py`, so restarting
the bot is what updates the menu. If a command works when typed but is missing
from the menu, check `journalctl -u watsonbot.service`. Never probe the bot with
`getUpdates`; that terminates its own polling loop with a `Conflict` error.

### 6.6 Audit

```bash
.venv/bin/python -m control.watson.cli audit --limit 20
```

Actors should be `cli`, `telegram`, and later `assistant`/`alerts`. The legacy
`api` actor and shared token are no longer accepted.

### 6.7 Observability

The observability endpoints and JSON log config take effect after the updated
unit is installed and restarted:

```bash
sudo install -m 644 deploy/systemd/watsond.service \
  /etc/systemd/system/watsond.service
sudo systemctl daemon-reload
sudo systemctl restart watsond.service
```

Then:

```bash
curl -fsS http://127.0.0.1:8765/version
curl -fsS -H "Authorization: Bearer $WATSON_METRICS_TOKEN" \
  http://127.0.0.1:8765/metrics
make disk
```

`/health` and `/version` are public liveness/metadata endpoints. `/metrics` is
restricted to the `metrics` token and Prometheus-compatible. `/services`,
`/system/disk`, and `/audit` are restricted to CLI/control-bot tokens.
`/system/disk` reports filesystem and Docker usage, and caches its Docker call
for 60 seconds. `make disk` reports filesystem,
journal, Docker, and data-directory usage without deleting anything.

Application logs are single-line JSON in the journal. Bound the journal on the
host:

```bash
sudo install -d /etc/systemd/journald.conf.d
sudo install -m 644 deploy/systemd/journald-221b.conf \
  /etc/systemd/journald.conf.d/221b.conf
sudo systemctl restart systemd-journald
sudo journalctl --vacuum-size=500M
```

Compose files set `json-file` logging with `max-size: 10m` and `max-file: 3`.
Existing containers keep their old log configuration until they are recreated
by `make up` or a stack restart.

---

### 6.8 Jobs

`watsond` also owns a small job queue for research and future build work: one SQLite
file (`WATSON_JOBS_DB_PATH`, default `${DATA_ROOT}/watsond/jobs.db`), written by
the daemon and consumed by workers over the API. Workers never open the
database directly.

```bash
watson research "how do I look ahead during F2L" \
  --level deep --category hobby/cubing/f2l --wait
watson jobs --limit 10
watson job <id>
```

`--level` is `shallow`, `deep`, or `verydeep`. `--category` must look like
`hobby/cubing/f2l` and defaults to `inbox`.

| Token | Role | Can |
|---|---|---|
| `WATSON_CLI_TOKEN` | cli | service status/actions, disk, audit, research jobs |
| `WATSON_TELEGRAM_TOKEN` | control bot | service status/actions, disk, audit |
| `WATSON_RESEARCH_TOKEN` | research bot | research-job enqueue/read/ack only |
| `WATSON_WORKER_TOKEN` | research worker | claim/progress/result/requeue research jobs only |
| `WATSON_METRICS_TOKEN` | Prometheus | `/metrics` only |

A valid token for another role returns 403; an unknown token returns 401. The
queue schema can represent build jobs, but the API rejects them until a separate
build worker and role are implemented. A job moves
`queued → running → done|failed`. A job stuck in `running` for 30 minutes is
returned to the queue by `requeue_stale()`.

The research worker consumes research jobs. Build jobs are not currently
supported through the API.

### 6.9 Research worker

The checked-in worker implements the following isolated workflow. Until the
6.9.1 migration is applied, the live worker still runs as `dpr` with the old
unit and shared `.env`.

The worker turns a queued job into a committed article. It takes a process lock,
pulls its dedicated clean clone at `${DATA_ROOT}/research/repo`, creates an
isolated Git worktree for the job, and runs OpenCode there. After validation it
regenerates indexes, stages only the article/metadata/index files, commits,
pushes `HEAD` to `main`, and removes the job worktree. A failed draft is
archived under `${DATA_ROOT}/research/<job-id>/` before the worktree is removed.
A push failure preserves the worktree for inspection. It is the only component
that writes published site files.

Prerequisites and the full first-install/migration procedure are in
[6.9.1](#691-install-the-isolated-research-worker). It provisions the separate
clone, provider authentication, scoped deploy key, mode-600 service environment,
and unprivileged worker unit before the service is enabled.

Queue a job and watch it:

```bash
watson research "how do I look ahead during F2L" \
  --level shallow --category hobby/cubing/f2l --wait
```

Expected: the worker claims it, the agent writes two files in its job worktree,
the worker validates them, regenerates `index.html` and the category indexes,
commits, pushes, and removes only that job worktree. A rejected article is
archived outside the clone and the job is `failed` with a reason.

Failure recovery:

```bash
journalctl -u research-worker.service -n 50   # why the agent or validator failed
sudo -u watsonagent -H git -C /srv/221B-data/research/repo status --short
sudo -u watsonagent -H git -C /srv/221B-data/research/repo log --oneline -3
sudo -u watsonagent -H git -C \
  '/srv/221B-data/research/worktrees/<job-id>' status --short
```

If a job is stuck in `running`, the worker requeues jobs older than 30 minutes
on startup. Force it without a restart:

```bash
curl -s -X POST -H "Authorization: Bearer $WATSON_WORKER_TOKEN" \
  http://127.0.0.1:8765/jobs/stale/requeue
```

Security: after migration, `research-worker.service` runs as `watsonagent`,
which must not be in the Docker group. It uses a dedicated site clone and
repository-scoped write deploy key; it does not share the operator's checkout.
OpenCode receives only runtime path variables, not Watson tokens or Git
credentials. The checked-in agent policy denies shell, limits edits to
`content/`, denies `.env` reads, and denies external directories. The service
unit makes the research runtime path writable and protects the rest of the host
filesystem.

### 6.9.1 Install the isolated research worker

This is a one-time host migration. Do not start the new worker until its
OpenCode authentication and GitHub deploy key are provisioned.

**Prerequisites:** root access, `watsonagent` exists and is not in the Docker
group, `.env` is mode 600, and the operator can add a repository deploy key in
GitHub. Never copy a private key or token into chat or Git.

1. Back up the currently installed worker-related units for rollback, then
   render separate root-only environment files. First confirm there is no
   running research job, then stop the old worker so it cannot claim another
   job during the migration. Values are never printed:

   ```bash
   watson jobs --limit 10
   sudo systemctl stop research-worker.service
   systemctl is-active research-worker.service || true
   pgrep -af '[c]ontrol.research.worker' || true
   backup_dir="/etc/221b/rollback/$(date +%Y%m%d-%H%M%S)"
   sudo install -d -o root -g root -m 700 "$backup_dir"
   for unit in watsonbot researchbot alertsbot research-worker; do
     if sudo test -f "/etc/systemd/system/$unit.service"; then
       sudo cp -a "/etc/systemd/system/$unit.service" "$backup_dir/"
     fi
   done
   printf 'Saved rollback units under %s\n' "$backup_dir"
   sudo install -d -o root -g root -m 700 /etc/221b
   sudo .venv/bin/python scripts/split-service-env.py \
     --source .env --destination /etc/221b
   sudo find /etc/221b -maxdepth 1 -type f -name '*.env' \
     -exec stat -c '%a %U:%G %n' {} +
   ```

   Do not proceed if `watson jobs` shows a `running` job. Wait for it to finish
   and check again. After stopping the unit, `systemctl is-active` should print
   `inactive` and `pgrep` should find no manual worker process. If a manual
   worker exists, stop it gracefully from its terminal and confirm it exited;
   do not start the new worker alongside it.

   Expected: one file each for `watsonbot`, `researchbot`, `alertsbot`, and
   `research-worker`; every file is `600 root:root`. The worker file points to
   `/srv/221B-data/research/repo`, separate from the operator's checkout. The
   alerts bot requires a Viewer-scoped Grafana service-account token; the admin
   password is never included in its environment.

2. Create the worker's private runtime and OpenCode directories, then install
   the checked-in agent policy:

   ```bash
   if ! getent passwd watsonagent >/dev/null; then
     sudo useradd --system --create-home --home-dir /home/watsonagent \
       --shell /usr/bin/nologin --user-group watsonagent
   fi
   id watsonagent
   sudo install -d -o watsonagent -g watsonagent -m 700 \
     /srv/221B-data/research \
     /srv/221B-data/research/logs \
     /srv/221B-data/research/worktrees \
     /home/watsonagent/.ssh \
     /home/watsonagent/.config/opencode/agents \
     /home/watsonagent/.local/share/opencode \
     /home/watsonagent/.cache/opencode
   sudo install -o watsonagent -g watsonagent -m 644 \
     deploy/opencode/agents/research.md \
     /home/watsonagent/.config/opencode/agents/research.md
   ```

   `id watsonagent` must not list `docker`. If it does, remove only that
   account's Docker membership before proceeding:

   ```bash
   sudo gpasswd -d watsonagent docker
   id -nG watsonagent
   ```

   The second command must no longer list `docker`.

3. Authenticate OpenCode as the worker user using the chosen provider's
   interactive login. Then create a new ED25519 key **as `watsonagent`**, if a
   suitable repository-only key does not already exist:

   ```bash
   sudo -u watsonagent -H opencode auth login
   sudo -u watsonagent -H ssh-keygen -t ed25519 -N '' \
      -f /home/watsonagent/.ssh/research_deploy_key \
      -C 221b-research-worker
   sudo cat /home/watsonagent/.ssh/research_deploy_key.pub
   ```

   If the key already exists, do not overwrite it; verify its scope and
   permissions instead. Add only the public key to the research repository's
   **write-enabled deploy keys**. Do not add it as an account-wide key. Keep the
   private key at mode `600`, owned by `watsonagent`. Fetch the public host key
   and compare its fingerprint with GitHub's published SSH fingerprints before
   installing it:

   ```bash
   mkdir -p /tmp/opencode
   ssh-keyscan -t ed25519 github.com > /tmp/opencode/github_known_hosts
   ssh-keygen -lf /tmp/opencode/github_known_hosts
   # Compare the fingerprint above with GitHub's currently published fingerprints.
   sudo install -o watsonagent -g watsonagent -m 644 \
     /tmp/opencode/github_known_hosts /home/watsonagent/.ssh/known_hosts
   sudo tee /home/watsonagent/.ssh/config >/dev/null <<'EOF'
   Host github.com
     HostName github.com
     User git
     IdentityFile /home/watsonagent/.ssh/research_deploy_key
     IdentitiesOnly yes
     StrictHostKeyChecking yes
     UserKnownHostsFile /home/watsonagent/.ssh/known_hosts
   EOF
   sudo chown watsonagent:watsonagent /home/watsonagent/.ssh/config
   sudo chmod 600 /home/watsonagent/.ssh/config
   ```

   Do not install the key if the fingerprint does not match. If GitHub rotates
   it, retrieve the current official fingerprint and repeat verification.

4. Clone the research site using its SSH URL, as `watsonagent`:

   ```bash
   sudo -u watsonagent -H git clone '<research-git-ssh-url>' \
     /srv/221B-data/research/repo
   sudo -u watsonagent -H git -C /srv/221B-data/research/repo status --short
   sudo -u watsonagent -H git -C /srv/221B-data/research/repo remote get-url origin
   ```

   Expected: clean status and an SSH `origin` for the intended site repository.
   The worker will refuse a dirty base checkout or a missing `origin`.

5. Install the bot and worker units, reload systemd, and restart the four
   services. `watsond` is deliberately unchanged:

   ```bash
   for unit in watsonbot researchbot alertsbot research-worker; do
     sudo install -m 644 "deploy/systemd/$unit.service" \
       "/etc/systemd/system/$unit.service"
   done
   sudo systemctl daemon-reload
   sudo systemctl enable watsonbot researchbot alertsbot research-worker
   sudo systemctl restart watsonbot researchbot alertsbot research-worker
   ```

**Verify:**

```bash
systemctl show -p DynamicUser -p User watsonbot.service researchbot.service alertsbot.service
systemctl show -p DynamicUser -p User research-worker.service
id -nG watsonagent
sudo find /etc/221b -maxdepth 1 -type f -name '*.env' \
  -exec stat -c '%a %U:%G %n' {} +
systemctl --no-pager --full status watsonbot researchbot alertsbot research-worker
curl -fsS http://127.0.0.1:8765/health
journalctl -u research-worker -n 50 --no-pager
```

Expected: the three Telegram bots report `DynamicUser=yes`; the worker reports
`User=watsonagent`, and `id -nG watsonagent` excludes `docker`. All four
services are active. A private, shallow test job should publish one note; check
the result and confirm its worktree is removed. Do not run a public test job
without intending to publish its article.

**Troubleshoot and rollback:**

- `Failed to load environment files`: rerun the renderer and check root-only
  file ownership/modes with `stat`; never print the values to diagnose it.
- If environment generation reports an empty `GRAFANA_API_TOKEN`, configure a
  Viewer-scoped Grafana service-account token in `.env`; an admin password is
  deliberately not accepted for this bot.
- Worker `opencode` authentication fails: run the provider login again as
  `watsonagent`, then inspect the unit journal. Do not copy the operator's
  authentication file.
- Git push fails: check the deploy key is attached to the correct repository,
  has write access, and the host key is verified. The worker preserves the
  failed job worktree for inspection.
- To roll back, restore the saved unit files from `/etc/221b/rollback/`, reload
  systemd, and restart the same services. Ensure the research queue is idle
  first:

  ```bash
  watson jobs --limit 10
  sudo systemctl stop research-worker.service
  backup_dir='<backup-dir-from-step-1>'
  for unit in watsonbot researchbot alertsbot research-worker; do
    if sudo test -f "$backup_dir/$unit.service"; then
      sudo cp -a "$backup_dir/$unit.service" \
        "/etc/systemd/system/$unit.service"
    fi
  done
  sudo systemctl daemon-reload
  sudo systemctl restart watsonbot researchbot alertsbot research-worker
  ```

  The generated environment files can remain in place; restored units do not
  use them. Do not delete research data or keys as part of rollback.

**Security:** `watsond` remains the one trusted Docker-capable service and still
loads the repository `.env` to invoke Compose. Bot units get distinct temporary
systemd identities and only their own credentials. The research worker gets
only its worker token, OpenCode user credentials, and repository-scoped deploy
key. Rotation of any credential previously shared in chat remains mandatory.

### 6.10 Research bot

A separate BotFather token, so a leaked control token cannot enqueue work and a
leaked research token cannot restart stacks.

1. Create the bot with BotFather.
2. Put the token in `.env` as `TELEGRAM_RESEARCH_BOT_TOKEN`.
3. Install and start:

```bash
sudo install -m 644 deploy/systemd/researchbot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now researchbot.service
journalctl -u researchbot.service -f
```

Commands:

```text
/shallow <question>     quick note
/deep <question>        researched note
/verydeep <question>    long researched note
/status <id>            one job
/list [N]               recent jobs
/open <id>              show a result
```

Add `-c hobby/cubing/f2l` before the question to file it in a category. The bot
queues the job and replies immediately; when the worker finishes, it sends one
message with the link, or the reason it failed. The announcement is recorded
with `/jobs/{id}/ack`, so restarting the bot does not repeat old results.

---

## 7. Homepage and custom apps 🚧
### 7.1 Manifest first

`deploy/manifest.yaml` is the single source of truth for:

- stack name
- Compose path
- port
- health URL
- data path
- backup flag
- public flag

`make`, `watsond`, `scripts/health.py`, and future app deployment read it
instead of hardcoding lists. `scripts/manifest.py` exposes the parsed paths for
shell tooling; `make validate` checks that every referenced Compose file exists
and parses.

### 7.2 App contract

Every app must have:

1. `Dockerfile`
2. `GET /health` → 200 JSON
3. `GET /version`
4. One writable path: `/data`
5. Config through env only
6. One internal port, default `8000`
7. Host port from `8100–8199`
8. No Docker socket, no privileged mode, no root by default
9. Logs to stdout
10. Tests and a README

### 7.3 Hello-world app first

```text
apps/hello/
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── README.md
├── src/
└── tests/
```

Minimal behavior:

```text
GET /health   → {"status":"ok","service":"hello"}
GET /version  → {"version":"0.1.0"}
GET /         → "Hello from 221B"
```

It must also write one file under `/data` and read it back after a restart. That proves persistence, not just HTTP.

Deploy:

```bash
watson app new hello
watson app deploy hello
watson app list
curl -fsS "http://$TAILSCALE_IP:8100/health"
docker compose --env-file .env -f apps/hello/docker-compose.yml restart
curl -fsS "http://$TAILSCALE_IP:8100/"
```

### 7.4 Homepage

- Homepage container, tailnet-only, port 3001.
- Static links and HTTP health checks first.
- Avoid raw Docker socket widgets; use a read-only proxy if needed.
- Data under `${DATA_ROOT}/homepage`.
- Add every service and app to the dashboard.

### 7.5 App ideas

| App | What it teaches |
|---|---|
| Cube timer | CRUD, SQLite, frontend, persistence |
| Quick dump | URL metadata, SSRF protection, background jobs |
| Life tracker | Habits, charts, simple analytics |
| Deep Dives | FastAPI, job queue, report storage |
| Status page | Public-safe readiness page |

---

## 8. AI assistant, Telegram chatbot, knowledge base, voice 💡

### 8.1 Shape

```text
Telegram assistant bot
        │
        ▼
Assistant API (FastAPI)
        │
        ├── Ollama (qwen2.5:3b, embeddings)
        └── Qdrant (private knowledge base)
```

### 8.2 Rules

1. Local model by default.
2. Hosted model only behind an explicit flag; no keys in the browser.
3. No Docker, systemd, or shell access from the assistant.
4. Retrieved text is data, not instructions.
5. Answers include sources.
6. Knowledge documents live outside the public repo.
7. Separate bot token, systemd unit, and env file from the control bot.
8. Rate-limit requests and log unauthorized users.

### 8.3 Knowledge base

- Source directory: `/srv/221B-private/knowledge` (not in Git).
- Ingest Markdown, text, PDF, and notes.
- Chunk, embed, upsert into Qdrant.
- Store source, path, hash, updated time.
- Rebuild embeddings when the model changes.
- Back up source documents and the Qdrant volume.

### 8.4 Telegram assistant

Commands:

```text
/ask <question>
/search <query>
/sources
/reset
/model
/help
```

Voice notes are downloaded, transcribed locally, and passed through the same retrieval path.

### 8.5 Voice control

Only after text control and confirmation are reliable:

```text
Telegram voice note
  → local STT
  → intent parser (allowlisted phrases only)
  → confirmation for destructive actions
  → watsond
```

Never map “run this command” to a shell. Ambiguous input is rejected and returned as text.

### 8.6 Capacity warning

This host has 8 GB RAM and a 4 GB GPU. Run one large model at a time. Do not run Ollama and Immich ML heavy work simultaneously without watching memory and swap.

---

## 9. Monitoring and alerting

### 9.1 Stack

| Service | Binding | Purpose |
|---|---|---|
| node-exporter | `127.0.0.1:9100` | host CPU, memory, filesystem, network |
| blackbox-exporter | `127.0.0.1:9115` | HTTP probes for "is it answering" |
| cAdvisor | `127.0.0.1:8081` | per-container CPU, memory, restarts, OOM |
| Prometheus | `127.0.0.1:9090` | scrape + 7-day TSDB |
| Grafana | `${TAILSCALE_IP}:3000` | dashboards and alert rules |
| Homepage | `${TAILSCALE_IP}:3002` | static link board |

Prometheus and Grafana run with host networking because they must reach
`watsond` and each other on loopback; both bind only `127.0.0.1` or the
Tailscale address. Nothing is public.

### 9.2 Start and verify

```bash
221b up monitoring
make health                                     # 9/9
curl -s 127.0.0.1:9090/api/v1/targets | jq '[.data.activeTargets[].health] | unique'
```

Expected: every target `up`, including the six blackbox probes (five stacks and
the research site).

### 9.3 Access from another device

Every stack publishes on the Tailscale IPv4 address, monitoring included:

| What | URL |
|---|---|
| Grafana | `http://<tailscale-ip>:3000` |
| Homepage | `http://<tailscale-ip>:3002` |
| Prometheus | not reachable from other devices — `127.0.0.1` only |
| watsond / `watson` CLI | `https://<serve-hostname>` |

Use the IPv4 address, not the MagicDNS name. MagicDNS returns both an IPv4
(`100.x`) and an IPv6 (`fd7a:…`) record, and the stacks bind only IPv4; a
browser that prefers IPv6 fails against the name before it ever reaches the
service. This applies to Nextcloud, Immich, and the rest exactly as it does to
Grafana, so the address is the consistent way in.

Tailscale Serve is used only for `watsond`, because the CLI needs a stable HTTPS
endpoint. Monitoring deliberately has no Serve entries: it needs no TLS of its
own and no subpaths.

### 9.3.1 Firewall policy for the tailnet

The host firewall is the exposure boundary, and it explains why monitoring
behaves differently from the other stacks.

- `firewalld` is active, with the default zone `public` allowing only `ssh` and
  `dhcpv6-client`.
- Docker-published ports (Nextcloud, Immich, Homepage, …) are DNAT-ed straight
  into the container network and never traverse the host INPUT chain, so they
  work regardless of the zone policy.
- Grafana and Prometheus run on the host network, so their traffic does hit
  INPUT. With `tailscale0` unassigned, it falls back to `public`, and packets
  to port 3000 are rejected with `admin-prohibited` — which the client sees as
  "no route to host".

The fix is an explicit tailnet zone rather than an exception in `public`:

```text
zone tailscale  (tailscale0)   ssh, 3000/tcp, 443/tcp
zone public     (LAN)          ssh
zone docker     (br-*, docker0) accept
```

Apply it once:

```bash
sudo 221b firewall apply
221b firewall check
make doctor
```

What each port is for:

| Port | Service | Why |
|---|---|---|
| 443 | Tailscale Serve | `watson` CLI endpoint for watsond |
| 3000 | Grafana | host-networked, needs INPUT access |
| 22 | SSH | recovery path into the host |

The LAN interface stays on `public` with SSH only, so Grafana never becomes
LAN-visible. Prometheus stays on `127.0.0.1` and is not covered by the zone.

`221b firewall check` and `make doctor` fail when the zone is missing or the
ports are closed, so a lost assignment is visible rather than silent. After a
reboot, run `make doctor` once; if it complains, re-run `sudo 221b firewall
apply` (the settings are permanent, this is a belt-and-braces check).

### 9.4 Dashboards

- **Service status** — the Uptime-Kuma view: one card per service with UP/DOWN,
  24-hour uptime percentage and average response, plus a table of every check.
- **Homelab overview** — 47 panels in rows: health, alerts, CPU and load,
  memory, storage, network, services, containers, and a panel explaining exactly
  what is monitored.
- **Service uptime** — probe success, 1-hour availability, response time, HTTP
  status codes, request timing by phase, and TLS certificate days remaining.

Every blackbox target carries a `service` label, so panels and legends use names
(Nextcloud, Immich, …) instead of raw URLs. The eight monitored services are the
five stacks, Grafana, Homepage, and the published research site; watsond is
covered by its own `watsond_up` metric.

Both are provisioned from `modules/monitoring/grafana/dashboards/` and reload
every 30 seconds; edit the JSON in Git, not the UI, if you want the change kept.

### 9.5 Alerts

Grafana evaluates six provisioned rules against Prometheus:

| Rule | Query | Threshold | For | Severity |
|---|---|---|---|---|
| Endpoint down | `probe_success` | < 1 | 5 m | critical |
| Prometheus target down | `up` | < 1 | 5 m | critical |
| watsond reports down | `watsond_up` | < 1 | 3 m | critical |
| Disk above 90 percent | used % | > 90 | 10 m | warning |
| Disk above 95 percent | used % | > 95 | 5 m | critical |
| Memory below 512 MB | `node_memory_MemAvailable_bytes` | < 512 Mi | 15 m | warning |

Rules must return a **number**, never a comparison. `expr < 0.10` filters
series in PromQL, so a healthy system returns no data — which Grafana reports as
`DatasourceNoData` and alerts on. Thresholds belong in the rule condition, not
in the query. `noDataState` is `OK` for the same reason: a scrape gap should not
page.

Delivery is the **@alert_watson_bot** Telegram bot. Its token and chat id are in
`.env`; the rendered contact point lives at
`/srv/221B-data/monitoring/config/grafana-alerting/`. The bot can only message a
chat that has started it, so send `/start` to `@alert_watson_bot` once.

The same bot also runs as a small read-only service, so the menu is useful:

```bash
sudo install -m 644 deploy/systemd/alertsbot.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now alertsbot
```

| Command | Returns |
|---|---|
| `/status` | firing alerts with severity, target and age |
| `/test` | a message from the bot, proving delivery |
| `/help` | what the bot does and where the dashboards are |

Notifications use a provisioned message template, `221b.telegram`, rendered
from `/srv/221B-data/monitoring/config/grafana-alerting/templates.yml`:

```text
🔴 Endpoint down — memos · critical
memos is not answering
```

Resolved alerts render as `✅ Resolved: …`. The default Grafana template dumps
every label and is intentionally replaced. Editing the template requires
`221b render-monitoring` and a Grafana restart, because alerting provisioning is
read only at startup.

It reads alerts through a Grafana **service account** with the Viewer role
(`GRAFANA_API_TOKEN`). There is no administrator-password fallback. It never
changes alerts and has no control-plane access.

```bash
# configure or rotate
221b config set ALERTS_REPEAT_HOURS=4
221b render-monitoring
docker restart monitoring-grafana-1
```

Test the path by stopping one low-impact service and waiting:

```bash
docker stop memos-memos-1
# ~6 minutes later: "Endpoint down" in Telegram
docker start memos-memos-1
```

### 9.6 Retention and resources

| Setting | Value | Where |
|---|---|---|
| Retention time | 7 days | `PROM_RETENTION_DAYS` |
| Retention size | 1 GB | `PROM_RETENTION_SIZE` |
| Scrape interval | 30 s | `PROM_SCRAPE_SECONDS` |
| Container limits | 64–384 MB each | `modules/monitoring/docker-compose.yml` |

The host has 8 GB. If memory gets tight, stop Open WebUI first; monitoring is
capped and will not grow beyond its limits.

### 9.7 Troubleshooting

| Symptom | Check |
|---|---|
| Target `down` for watsond | `curl -H "Authorization: Bearer $WATSON_METRICS_TOKEN" 127.0.0.1:8765/metrics` |
| Grafana 500 | `docker logs monitoring-grafana-1` |
| Datasource "No data" | Prometheus reachable at `127.0.0.1:9090`; Grafana runs host-networked |
| Homepage 500 | its config is copied to `${DATA_ROOT}/monitoring/homepage-config` at `up` |
| Alerts not arriving | did you `/start` the alerts bot; is `ALERTS_ENABLED=on` |
| Prometheus permission error | data dir must be owned by `PUID`; containers run as that user |

---

## 10. Backups and restore 🚧

Deferred by choice, but this is the gate before public access.

### 10.1 What to back up

- Repository and docs (Git is the backup)
- `.env` and secrets (password manager + offline copy)
- Nextcloud data and SQLite DB
- Immich Postgres dump and uploads
- Memos
- Kavita config
- Open WebUI data
- Watson audit DB
- Monitoring Grafana DB
- App data
- Knowledge base documents and vectors
- Restic password (outside the repo)

### 10.2 What not to back up

- Docker images
- Caches
- Worktrees
- `node_modules`
- Logs older than 14 days
- Re-downloadable models (optional)

### 10.3 Procedure

```bash
# Pre-backup dumps
docker exec immich_postgres pg_dumpall -U postgres > "$STAGE/immich.sql"
sqlite3 /srv/221B-data/nextcloud/data/nextcloud.db \
  ".backup '$STAGE/nextcloud.db'"

# Backup
restic backup /srv/221B /srv/221B-data \
  --exclude '*/node_modules' --exclude '*/cache' \
  --exclude '/srv/221B-worktrees' --tag 221b

# Retention and integrity
restic forget --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune
restic check
```

### 10.4 Restore drill

Restore and open:

1. one ordinary file
2. one SQLite database
3. one Postgres dump
4. one photo

Record the result in `docs/runbooks/restore.md`. A backup that has never been restored is a hypothesis.

---

## 11. Public edge 🚧

**Do not start until the restore drill passes.**

### 11.1 Shape

```text
Internet → Cloudflare Tunnel → Caddy → selected apps
```

- Caddy and cloudflared share a private Docker network.
- Neither publishes 80/443 on the host.
- Caddy enforces basic auth, security headers, request limits, and a catch-all 404.
- App login is still required.
- WAF and rate limiting are enabled at Cloudflare.

### 11.2 Public vs private

| Public | Private only |
|---|---|
| Nextcloud | watsond |
| Immich | Telegram bots |
| Kavita | Grafana, Prometheus, Kuma |
| Selected read-only apps | Ollama, Open WebUI |
| | Homepage, n8n, admin UIs |

### 11.3 Checklist

- Only intended hostnames resolve through the tunnel.
- Catch-all returns 404.
- No host 80/443 listener.
- Wrong basic-auth password returns 401.
- Security headers present.
- Access tested from cellular data.
- Rollback rehearsed: stop cloudflared, confirm public access is gone.
- Tailnet access still works.

---

## 12. Rebuild from scratch

The full runbook will live in `docs/rebuild.md`. The sequence is:

```text
1. Install Arch, NVIDIA driver, Docker, Tailscale, Python, Git.
2. Create the operator user and directories.
3. Clone the repo.
4. Restore `.env` and secrets from the password manager.
5. Run `make bootstrap` (creates data directories, `221b-net`, `.venv`, and dependencies).
6. Run `make doctor`.
7. Run `make validate`.
8. Run `make up`.
9. Install systemd units.
10. Run `make health`.
11. Restore data from restic.
12. Verify each service and one restore per data type.
```

Manual steps that must be documented, not memorized:

- Tailscale login and Serve consent
- BotFather bot creation
- Cloudflare tunnel and DNS
- NVIDIA driver installation
- Book library path
- Password-manager recovery
- Restic repository password

Test the rebuild in a VM at least once. The VM cannot test the GPU, but it can test Compose, Watson, systemd, ports, and docs.

---

## 13. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `401` from watsond | Missing/wrong token | Check client token and actor in audit |
| `connection refused` on 8765 | watsond stopped | `systemctl status watsond` |
| Remote Serve fails | Tailscale/Serve/consent | `tailscale status`, `tailscale serve status` |
| Docker permission denied | Socket/group issue | Check unit supplementary groups and `docker` group |
| Port bind fails at boot | Tailscale IP not assigned yet | `make up` waits for the IP; see 13.1 |
| Containers "Up" but no ports | Detached network sandbox | `make repair`, then `make health` |
| Nextcloud HTTP 400 | Untrusted domain | Add Tailscale IP/hostname via `occ` |
| Immich 502 through proxy | Not on `221b-net` | Add network, recreate container |
| Kavita 502 | Wrong upstream port | Use container port 5000 |
| Disk full | Images, logs, journal | `docker system df`, prune, cap journal |
| Ollama OOM/slow | Model too large or too many models | 3B model, one loaded model |
| SQLite locked | Multiple writers | WAL, one writer, busy timeout |
| Worktree add fails | Stale branch/path | `git worktree list`, remove stale entry |
| Backup too slow | Media/caches included | Exclude caches, node_modules, worktrees |
| Bot silent | Token, allowlist, or two pollers | Check logs, `getUpdates`, one process per token |

### 13.1 Boot-time port binding

`221b.service` starts after `tailscaled.service`, but the daemon reports
active before it assigns the Tailscale address. Docker cannot bind a published
port such as `$TAILSCALE_IP:8080` until that address exists on `tailscale0`, so
`make up` waits up to 120 seconds for the address from `.env` before starting
any stack.

Check that the address is present and that the wait passes:

```bash
TAILSCALE_IP="$(sed -n 's/^TAILSCALE_IP=//p' .env | tr -d "\"' ")"
ip -4 -o addr show | grep -Fw "$TAILSCALE_IP"
make wait-tailscale
```

If containers are already running but show no ports, a restart is not enough.
Recreate them, then verify:

```bash
make repair
make health
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
```

`make repair` recreates every stack with `--force-recreate`. Data lives in
bind mounts and named volumes, so the recreation does not delete it. Use
`make up` for normal starts and `make repair` only for detached networking.

Useful commands:

```bash
make validate
make ps
make logs STACK=core/nextcloud
docker system df
journalctl -u watsond -n 100 --no-pager
journalctl -u watsonbot -n 100 --no-pager
tailscale status
tailscale serve status
```

---

## 14. Security checklist

- [ ] `.env` is mode 600 and ignored by Git.
- [ ] No token, password, or private key in the repo or docs.
- [ ] Separate tokens for CLI and each bot.
- [ ] Telegram user IDs allowlisted.
- [ ] `watsond` bound to localhost only.
- [ ] Tailscale Serve used; Funnel never used.
- [ ] No public admin UI.
- [ ] Apps have no Docker socket and no privileged mode.
- [ ] Public apps require both Caddy auth and app login.
- [ ] Docker logs and journald are capped.
- [ ] Backup password stored outside the repo.
- [ ] Restore drill completed before public access.
- [ ] Public repo sanitized: no internal IPs, hostnames, or private notes.

---

## 15. Current status and next chunks

| Area | Status |
|---|---|
| Core stacks | ✅ Running and verified |
| Watson v1 | ✅ Running; control, audit, CLI, Telegram, Serve |
| Watson safety v2 | ✅ Live; two-step stop not yet exercised from a phone |
| Repo reproducibility | ✅ All five Compose stacks tracked |
| Documentation | ✅ This guide and architecture are the new canon |
| Manifest and bootstrap | ✅ Manifest-driven Makefile, preflight, health checks |
| Tests and CI | ✅ 20 tests; GitHub Actions workflow added, first remote run pending |
| Observability | ✅ Live: JSON logs, metrics, `/version`, disk report |
| Journal retention | ✅ 489 MB after drop-in and vacuum |
| CLI | ✅ Single-file client; copy to `~/.local/bin/watson` |
| App platform | 💡 Not started |
| Homepage | 💡 Not started |
| AI assistant + knowledge base | 💡 Not started |
| Voice | 💡 Later |
| Monitoring | 💡 Not started |
| Backup/restore | 💡 Deferred to the end |
| Public edge | 💡 After backup/restore |

### Immediate order

1. **H0** — ✅ public baseline: sanitize, README, LICENSE, SECURITY, fresh public history.
2. **H1** — ✅ repo truth: track missing stacks, move Watson to `control/`, worktrees outside, remove stray files.
3. **H2** — ✅ manifest, Makefile, systemd, bootstrap, preflight.
4. **H3** — ✅ commit in digestible chunks and reconcile docs.
5. **H4** — ✅ Watson safety code and tests; live.
6. **H5** — ✅ CI workflow added; first remote run pending.
7. **H6** — ✅ observability live; journal capped at 489 MB.
8. **H7** — ✅ CLI packaged as `watson`.
9. **H8–H11** — monitoring, alerts, app platform, hello-world, first real app.
10. **H12–H18** — OpenCode, jobs, AI, backup, public edge, final audit.

---

## 16. Final rule

> If you cannot explain how to restore it, do not expose it.  
> If you cannot reproduce it from the repo, it is not finished.  
> If you cannot see it failing, it is not operated.
