# 221B Homelab

A private, reproducible, single-node homelab that is operated from a phone or a laptop without exposing admin surfaces to the internet.

221B is built around **Docker Compose**, **Tailscale**, **FastAPI**, **SQLite**, and **local AI**. It is also a learning platform: the interesting part is not how many containers it runs, but the architecture, boundaries, and recovery path.

> **Status:** working private homelab. Core services, monitoring and alerts, the Watson control plane, Telegram bots, and the research pipeline are running. The public repository baseline and manifest-driven bootstrap are complete. App platform, backup/restore, public edge, AI assistant, and voice remain future work. See the [roadmap](#roadmap).

---

## Documentation

| Document                                  | Purpose                                                                                           |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------- |
| [Architecture](docs/architecture.md)      | Complete system design: access, control, services, apps, AI, data, security, operations, recovery |
| [Build & Operations Guide](docs/guide.md) | Canonical end-to-end build, run, verify, and rebuild guide                                        |
| [Lifecycle & Autostart](docs/lifecycle.md) | `221b` CLI, configuration file, boot modes, and recovery flows                                  |
| [Build Log](docs/221B-build-log.md)       | Human record of what was built, what broke, and what remains                                      |
| [AGENTS.md](AGENTS.md)                    | Working agreement for coding agents and contributors                                              |

Markdown is the canonical format. Legacy HTML drafts are kept out of the public
tree and are not extended.

---

## Architecture at a glance

```mermaid
flowchart LR
  subgraph Clients
    Phone
    Laptop
    Browser
  end

  subgraph Private["Private access"]
    TS["Tailscale tailnet"]
    Serve["Tailscale Serve"]
  end

  subgraph Control["Control plane"]
    W["watsond :8765"]
    A[("SQLite audit")]
    CLI["watson CLI"]
    Bots["Telegram bots"]
  end

  subgraph Services["Service plane"]
    NC["Nextcloud"]
    IM["Immich"]
    ME["Memos"]
    KA["Kavita"]
    HP["Homepage"]
    APPS["Custom apps"]
  end

  subgraph AI["AI plane"]
    OL["Ollama"]
    OW["Open WebUI"]
    RAG["Assistant API"]
    KB[("Knowledge base")]
  end

  Phone --> TS
  Laptop --> TS
  Browser --> TS
  TS --> Serve --> W
  TS --> NC
  TS --> IM
  TS --> ME
  TS --> KA
  TS --> HP
  TS --> APPS
  TS --> OW
  Bots --> W
  CLI --> Serve
  W --> NC
  W --> IM
  W --> ME
  W --> KA
  W --> A
  OW --> OL
  RAG --> OL
  RAG --> KB
```

The full design — trust boundaries, ports, data paths, token scopes, failure modes, and rebuild flow — is in [docs/architecture.md](docs/architecture.md).

---

## What is running

| Stack                | Access                      | Purpose                     |
| -------------------- | --------------------------- | --------------------------- |
| Nextcloud            | Tailscale                   | Files, calendar, contacts   |
| Immich               | Tailscale                   | Photos and videos           |
| Memos                | Tailscale                   | Quick notes                 |
| Kavita               | Tailscale                   | Books and comics            |
| Ollama + Open WebUI  | Tailscale                   | Local LLM and chat UI       |
| Monitoring           | localhost / Tailscale       | Prometheus, Grafana, Homepage, blackbox |
| watsond + watson CLI | localhost / Tailscale Serve | Allowlisted service control |
| Telegram bots        | Telegram                    | Control, research, and alert bots |
| Research worker      | localhost                   | OpenCode articles, validation, Git publish |
| 221b.service         | systemd                     | Boot orchestration          |

Private access is Tailscale-only. `watsond` stays on `127.0.0.1:8765`; remote CLI access goes through Tailscale Serve. Tailscale Funnel is never used.

---

## Design principles

- **Private by default.** Public access is an explicit exception.
- **Boring technology.** Compose, SQLite, systemd, Tailscale, FastAPI.
- **Allowlists over shell.** The control plane accepts fixed names and actions.
- **The repo is the source of truth.** If it is not documented and checked in, it is not reproducible.
- **Data lives outside the repo.** Runtime state goes under `/srv/221B-data`.
- **Least privilege.** Apps get no Docker socket; bots get only their own tokens.
- **Observable and recoverable.** Health checks, metrics, alerts, backups, and restore drills.
- **Small chunks.** Each capability is independently understandable, testable, and committable.

Non-goals for now: Kubernetes, high availability, multi-tenancy, public admin UIs, and arbitrary remote shell access.

---

## Repository layout

> Watson lives under `control/`. `apps/` is reserved for deployable apps.

```text
core/          always-on third-party stacks
modules/       optional stacks
control/       Watson daemon, CLI, bot, shared code
apps/          deployable apps built for 221B
deploy/        manifest, systemd units, templates
scripts/       bootstrap, preflight, backup
docs/          architecture, guide, runbooks, ADRs
tests/         unit and integration tests
```

Runtime paths:

```text
/srv/221B/              code and configuration
/srv/221B-data/         persistent data
/srv/221B-worktrees/    coding-agent worktrees
/etc/221b/              root-owned service environment files
```

---

## Quick start

```bash
git clone <REPO_URL> /srv/221B
cd /srv/221B
./bin/221b setup   # creates .env, data dirs, network, venv, dependencies
# edit .env with Tailscale IP, data root, passwords, and tokens
./bin/221b doctor
make validate
./bin/221b install-units
./bin/221b config apply
./bin/221b up
./bin/221b status
```

`221b` is the host lifecycle entry point. The Makefile remains available for
validation, tests, and compatibility commands.

Verify with the checks in the [Build & Operations Guide](docs/guide.md).

For Watson:

```bash
curl -fsS http://127.0.0.1:8765/health
curl -fsS -H "Authorization: Bearer $WATSON_CLI_TOKEN" \
  http://127.0.0.1:8765/services
```

### Use Watson from a laptop

`watson` is one stdlib-only file; no package install is required. The laptop
must be on the same tailnet. Copy the file and set the Serve URL plus the
server's `WATSON_CLI_TOKEN`:

```bash
mkdir -p ~/.local/bin
install -m 755 control/watson/cli.py ~/.local/bin/watson

export WATSOND_URL='https://<serve-hostname>'
read -rsp 'Watson CLI token: ' WATSON_CLI_TOKEN; echo
export WATSON_CLI_TOKEN

watson health
```

The full setup, including the PATH check, persistent token file, and
troubleshooting, is in [CLI from a laptop](docs/guide.md#64-cli-from-a-laptop).

Never commit `.env`, tokens, private keys, or real internal hostnames.

---

## Roadmap

| Phase   | Focus                                                                              |
| ------- | ---------------------------------------------------------------------------------- |
| H0      | ✅ Public baseline: sanitize docs, README, LICENSE, SECURITY, fresh public history |
| H1      | ✅ Repo truth: track missing stacks, move Watson to `control/`, worktrees outside  |
| H2      | ✅ Manifest, Makefile, systemd, bootstrap, preflight                               |
| H3      | ✅ Commit outstanding work; reconcile docs and build log                           |
| H4      | ✅ Watson safety: timeouts, confirmed stops, strict tokens, no OpenAPI             |
| H5      | ✅ Tests and CI: 110 tests, lifecycle tests, manifest and Compose validation       |
| H6      | ✅ Observability: JSON logs, metrics, `/version`, disk report, retention           |
| H7      | ✅ Single-file `watson` client; no package install                                 |
| H8–H9   | ✅ Monitoring and alerts live                                                      |
| H10–H11 | App platform and first real app: not started; Homepage is live in monitoring       |
| H12–H13 | ✅ OpenCode research worker and job queue live                                     |
| H14     | Local AI hardening                                                                 |
| H15     | Backup and restore (deferred by choice)                                            |
| H16     | Public edge (only after restore passes)                                            |
| H17     | Assistant bot, knowledge base, voice                                               |
| H18     | Final polish and audit                                                             |

---

## Security

- No secrets in Git. `.env` is ignored and mode 600.
- Separate tokens per client and bot.
- Telegram user-ID allowlist.
- No public admin interfaces.
- No Docker socket in apps.
- No Tailscale Funnel.
- AI assistant has no control-plane access.
- Public edge only after a restore drill.

See [docs/architecture.md](docs/architecture.md) for the full trust model.

---

## What this project demonstrates

- Designing a private access plane with Tailscale and Serve
- Building a small authenticated control plane with FastAPI and SQLite
- Enforcing allowlists instead of exposing a remote shell
- Running a resource-constrained multi-service host with Docker Compose
- Operating AI locally on a 4 GB GPU
- Thinking in terms of failure modes, observability, and recovery
- Documenting and rebuilding a system from a repository

---

## License

MIT. See [LICENSE](LICENSE).
