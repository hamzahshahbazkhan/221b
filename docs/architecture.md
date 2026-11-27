# 221B Homelab — Architecture

**Status:** living design document — current implementation plus target design  
**Last updated:** 2026-11-27
**Audience:** future me, collaborators, and reviewers  
**Related:** [README](../README.md) · [Build & Operations Guide](guide.md) · [Build Log](221B-build-log.md)

> This document describes the whole system: access, control, services, apps, AI, data, security, operations, and rebuild path. It is deliberately honest about what is implemented and what is still planned.

---

## 1. What 221B is

221B is a **private, single-node homelab** built to be:

- reachable from a phone or laptop without exposing admin surfaces to the internet
- reproducible from a Git repository and documented environment variables
- operable from Telegram and a CLI through a small, auditable control plane
- extendable with small self-built applications
- a learning platform for Docker, Tailscale, FastAPI, SQLite, observability, AI, and recovery
- a project that explains the reasoning, not just the containers

The long-term goal is an end-to-end personal platform: file storage, photos, notes, books, a homepage, custom apps, a local AI assistant, a Telegram chatbot, voice commands, monitoring, and a tested recovery path.

---

## 2. Design principles

| Principle | Meaning |
|---|---|
| **Private by default** | Every service binds to the tailnet or localhost. Public access is an explicit exception. |
| **One host, one operator** | Optimise for clarity and recovery, not high availability. |
| **Boring technology** | Docker Compose, SQLite, systemd, Tailscale, FastAPI. No Kubernetes, no service mesh. |
| **Allowlists over shell** | The control plane accepts fixed service names and fixed actions, never arbitrary commands or paths. |
| **Repo is the source of truth** | If it is not in Git and documented, it is not reproducible. |
| **Data lives outside the repo** | Runtime state goes under `/srv/221B-data`, never inside the public repository. |
| **Least privilege** | Apps get no Docker socket. Bots get only the tokens they need. The coding agent gets no Docker or sudo. |
| **Observable** | Every service has a health check; the host has metrics; failures produce alerts. |
| **Recoverable** | A rebuild path and a restore drill matter more than another feature. |
| **Small chunks** | Each capability is independently understandable, testable, and committable. |

### Non-goals for now

- High availability, clustering, or Kubernetes
- Multi-tenant users or public sign-up
- Public admin dashboards, Grafana, Prometheus, Portainer, or watsond
- Arbitrary remote shell access
- Four Telegram bots before the job queue exists
- Non-Docker host services (deferred; the template will exist for later)
- Backup destination purchase (deferred by choice; the risk is recorded)

---

## 3. At a glance

```mermaid
flowchart TB
  subgraph Clients["Clients"]
    Phone["Phone"]
    Laptop["Laptop"]
    Browser["Browser"]
  end

  subgraph Access["Access plane"]
    TS["Tailscale tailnet"]
    Serve["Tailscale Serve"]
    CF["Cloudflare Tunnel<br/>(later)"]
    Caddy["Caddy<br/>(later)"]
  end

  subgraph Control["Control plane"]
    W["watsond :8765"]
    Audit[("SQLite audit")]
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
    QD[("Qdrant / knowledge base")]
  end

  subgraph Ops["Operations"]
    MON["Prometheus + Grafana<br/>Uptime Kuma"]
    BK["restic backup<br/>(later)"]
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
  W --> Audit

  OW --> OL
  RAG --> OL
  RAG --> QD

  MON --> W
  MON --> NC
  MON --> IM
  MON --> ME
  MON --> KA
  MON --> APPS

  CF --> Caddy
  Caddy --> NC
  Caddy --> IM
  Caddy --> KA

  BK --> NC
  BK --> IM
  BK --> ME
  BK --> KA
  BK --> APPS
  BK --> QD
```

### Request flows

| Flow | Path | Authentication |
|---|---|---|
| Normal app access | Phone → Tailscale → service port | Tailscale device identity |
| Remote CLI | Laptop → Tailscale Serve → `127.0.0.1:8765` | CLI bearer token |
| Telegram control | Phone → Telegram → outbound polling bot → watsond | Telegram user allowlist + Telegram client token |
| Public app access | Internet → Cloudflare Tunnel → Caddy → selected app | Cloudflare/WAF + Caddy basic auth + app login |
| AI chat | Phone → Telegram assistant bot → assistant API → Ollama/Qdrant | Telegram allowlist + internal API token |
| Voice note | Telegram voice message → assistant bot → STT → assistant API | Telegram allowlist |
| Monitoring | Prometheus → exporters/watsond → alert path → phone | Internal only |

---

## 4. Planes and trust boundaries

| Plane | Responsibility | Components | Trust level |
|---|---|---|---|
| **Access** | Private and public entry | Tailscale, Tailscale Serve, Cloudflare Tunnel, Caddy | Internet-facing only through Caddy; no admin |
| **Control** | Authenticated operations | `watsond`, `watson` CLI, Telegram control bot, SQLite audit | High — can change containers |
| **Service** | User-facing applications | Nextcloud, Immich, Memos, Kavita, homepage, apps | Medium — app-level auth |
| **AI** | Local inference and retrieval | Ollama, Open WebUI, assistant API, Qdrant | Medium — private data, no Docker access |
| **Data** | Persistence and recovery | `/srv/221B-data`, SQLite, Postgres, restic later | High — protected and backed up |
| **Observability** | Detect and explain failure | node-exporter, Prometheus, Grafana, Uptime Kuma, alerts bot | Medium — no public exposure |
| **Coding** | Isolated code work | `watsonagent`, OpenCode, worktrees | Low — no Docker, no production secrets |
| **Public edge** | Deliberate public access | Cloudflare Tunnel + Caddy | External — only selected apps |

### Trust rules

1. The internet can reach **only** Caddy through Cloudflare Tunnel, and only for explicitly public apps.
2. `watsond` is never public. It binds to `127.0.0.1:8765` and is reached remotely only through Tailscale Serve.
3. Tailscale Funnel is never used for Watson.
4. Apps never receive the Docker socket, privileged mode, or arbitrary host mounts.
5. Telegram bots poll outbound. No inbound Telegram webhook is exposed to the internet.
6. The AI assistant cannot call Docker, systemd, or arbitrary tools. It can answer and retrieve from the knowledge base.
7. The coding agent works only in a Git worktree and cannot deploy.
8. Secrets are never committed, screenshotted, or pasted into chat.

---

## 5. Current implementation (verified 2026-11-27)

### Host

| Item | Value |
|---|---|
| Machine | ASUS TUF F15 |
| OS | Arch Linux |
| CPU | Intel Core i5-10300H, 4 cores / 8 threads |
| RAM | 7.6 GiB total, swap 3.8 GiB (memory pressure is real) |
| GPU | NVIDIA GTX 1650 Ti, 4 GiB |
| Disk | 476 GB, 84% used, ~81 GB free |
| Docker | 29.9.1, Compose 5.6.0 |
| Python | 3.14.8 in `.venv` |

### Running stacks

| Stack | Port | Access | Data |
|---|---|---|---|
| Nextcloud | 8080 | Tailscale IP | `/srv/221B-data/nextcloud` |
| Immich | 2283 | Tailscale IP | `/srv/221B-data/immich` |
| Memos | 5230 | Tailscale IP | `/srv/221B-data/memos` |
| Kavita | 5001 | Tailscale IP | `/srv/221B-data/kavita` |
| Ollama | 11434 | Tailscale IP | `/srv/221B-data/ollama` |
| Open WebUI | 11435 | Tailscale IP | `/srv/221B-data/openwebui` |
| Monitoring | 9090, 8081, 3000, 3002 | localhost / Tailscale IP | `/srv/221B-data/monitoring` |

All six stack health groups currently return 200. Nextcloud cron runs every five
minutes. Ollama has `qwen2.5:3b`. Open WebUI signup is disabled.

### Watson v1

| Component | Status |
|---|---|
| `watsond` | FastAPI, `127.0.0.1:8765`, systemd enabled |
| `watson` CLI | Health, services, start/stop/restart, disk, audit, jobs |
| `watsonbot` | Telegram control bot, user allowlist, systemd enabled |
| `researchbot` | Telegram research jobs and results, systemd enabled |
| `alertsbot` | Read-only Grafana alert bot, systemd enabled |
| `research-worker` | OpenCode job worker with per-job Git worktrees, systemd enabled |
| Audit | SQLite WAL; `cli`, `telegram`, and research actions are recorded |
| Jobs | SQLite queue behind the authenticated watsond API |
| Tokens | Separate CLI, Telegram, research, worker, and metrics tokens |
| Remote access | Tailscale Serve HTTPS works; `/health` returns 200 |
| Tests | 110 passing |
| Boot | `221b.service` starts Compose stacks after Tailscale and Docker |

### Known current gaps

- Backup destination is deferred; no backup currently exists. Public edge and
  destructive data work stay blocked until a restore drill passes.
- The Telegram two-step stop has not yet been exercised end to end from a phone.
- The research worker is a single process. One shallow job hit the 420-second
  agent timeout and still published after validation; timeout behavior needs a
  deliberate policy.
- Makefile and `221b` both expose host lifecycle operations. Consolidating them
  is the next maintenance task.
- Compose log bounds take effect only when containers are recreated.

The detailed gap list and chunk plan live in the architecture roadmap below and in the companion [guide](guide.md).

---

## 6. Target architecture

### 6.1 Network zones

```text
Internet
  │
  └── Cloudflare Tunnel (outbound from host)
        │
        └── Caddy (private Docker network)
              ├── Nextcloud
              ├── Immich
              └── Kavita
                  (selected public apps only)

Tailnet
  ├── service ports bound to TAILSCALE_IP
  ├── Tailscale Serve → 127.0.0.1:8765 → watsond
  └── admin interfaces (Grafana, Prometheus, Kuma, Open WebUI)

Host
  └── 127.0.0.1
        ├── watsond :8765
        ├── assistant API :8088 (planned)
        └── systemd services

Docker network 221b-net
  ├── core services
  ├── modules
  ├── apps
  └── monitoring
```

### 6.2 Port map

**Current**

| Port | Service | Bind | Notes |
|---|---|---|---|
| 2283 | Immich | Tailscale IP | Web UI/API |
| 5001 | Kavita | Tailscale IP | Host port → container 5000 |
| 5230 | Memos | Tailscale IP | Web UI |
| 8080 | Nextcloud | Tailscale IP | Host port → container 80 |
| 8765 | watsond | 127.0.0.1 | HTTPS via Tailscale Serve |
| 11434 | Ollama | Tailscale IP | API |
| 11435 | Open WebUI | Tailscale IP | Host → container 8080 |
| 443 | Tailscale Serve | Tailnet | HTTPS proxy to watsond |

**Planned**

| Port | Service | Bind | Notes |
|---|---|---|---|
| 3001 | Homepage | Tailscale IP | Dashboard |
| 3300 | Grafana | Tailscale IP | Never public |
| 3400 | Uptime Kuma | Tailscale IP | Never public |
| 6333 | Qdrant | Tailscale IP or internal | Knowledge base vectors |
| 8088 | Assistant API | 127.0.0.1 or Tailscale IP | Internal AI API |
| 8090–8099 | Reserved | Tailscale IP | Platform/AI helper apps |
| 8100–8199 | Generated apps | Tailscale IP | Port registry in manifest |
| 8788 | Alerts webhook | Tailscale IP | Internal notification gateway |
| 9090 | Prometheus | Tailscale IP | Never public |
| 9100 | node-exporter | Tailscale IP | Host metrics |

Rules:

- Every published port binds to `${TAILSCALE_IP}` unless it is explicitly localhost-only.
- No service publishes `0.0.0.0:80` or `0.0.0.0:443`.
- Public 80/443 is never opened on the host; Cloudflare Tunnel and Caddy stay inside Docker.
- Before assigning a new port, check the manifest, Compose files, and `ss -ltnp`.

### 6.3 Storage layout

```text
/srv/221B/                 # code and configuration only
/srv/221B-data/            # persistent runtime data
/srv/221B-worktrees/       # Git worktrees for coding agents (outside repo)
/etc/221b/                 # root-owned service env files, mode 600
```

Planned data root:

```text
/srv/221B-data/
├── nextcloud/
│   ├── html/
│   └── data/
├── immich/
│   ├── library/
│   └── postgres/
├── memos/
├── kavita/
├── ollama/
├── openwebui/
├── watsond/
├── monitoring/
│   ├── prometheus/
│   └── grafana/
├── apps/
│   └── <app>/
├── ai/
│   ├── qdrant/
│   └── assistant/
├── homepage/
└── backup-staging/        # temporary, never a backup destination
```

### 6.4 Data classification

| Class | Examples | Repo? | Backup? |
|---|---|---|---|
| Public code/config | Compose files, app source, docs | Yes | Git/GitHub |
| Secrets | `.env`, bot tokens, restic password | No | Password manager + offline copy |
| Personal data | Photos, notes, files, books | No | Yes, restic |
| App state | SQLite DBs, Postgres dumps, vectors | No | Yes, restic |
| Rebuildable | Images, caches, embeddings | No | Optional |
| Audit | Watson SQLite DB | No | Yes |

---

## 7. Components

### 7.1 Host and operating system

- Arch Linux, single user `dpr`, Docker group access.
- systemd is the process supervisor.
- `221b.service` starts Compose stacks after `tailscaled.service` and `docker.service`.
- `watsond.service` and `watsonbot.service` are separate units.
- Host-level concerns: Docker log rotation, journald cap, disk monitoring, NVIDIA driver updates.

### 7.2 Docker and Compose

- One directory per stack, one `docker-compose.yml` per stack.
- `name:` is set per stack so container names are predictable.
- `restart: unless-stopped` for always-on services.
- Health checks for stateful or critical services.
- The external network `221b-net` is shared; it is declared `external: true`.
- Data is bind-mounted from `${DATA_ROOT}`.
- Images should be pinned to explicit versions or digests before the public release.
- Resource limits are required for AI, Immich ML, and generated apps on an 8 GB host.

### 7.3 Tailscale

- Every device joins the tailnet; services bind to the host's Tailscale IP.
- Tailscale Serve provides private HTTPS for Watson only:
  `https://<serve-hostname>` → `http://127.0.0.1:8765`.
- Tailscale Funnel is forbidden.
- Tailscale ACLs can later restrict which devices reach which ports.
- Serve configuration must be verified after reboot.

### 7.4 Core service plane

| Service | Purpose | Data | Notes |
|---|---|---|---|
| Nextcloud | Files, calendar, contacts | HTML + SQLite + user data | Cron sidecar; trusted domains include Tailscale IP |
| Immich | Photos and videos | Uploads + Postgres | ML container is memory-hungry; pin versions |
| Memos | Quick notes | SQLite/DB under data root | Claim admin immediately |
| Kavita | Books/comics | Config + read-only library | Library is outside the repo |
| Homepage | Dashboard for all services | Config | Tailnet-only; avoid raw Docker socket widgets |

### 7.5 Watson control plane

**Current API**

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/health` | GET | No | Liveness, version, uptime |
| `/version` | GET | No | Build and manifest metadata |
| `/metrics` | GET | Yes | Prometheus-compatible operational metrics |
| `/services` | GET | Yes | Sanitized stack status |
| `/services/{name}/{action}` | POST | Yes | Start/stop/restart allowlisted stack |
| `/system/disk` | GET | Yes | Filesystem and Docker usage |
| `/jobs` | GET/POST | Yes | List or enqueue jobs |
| `/jobs/{id}` | GET | Yes | Job status and result |
| `/jobs/{id}/claim` | POST | Worker token | Take the oldest queued job |
| `/jobs/{id}/progress` | POST | Worker token | Record progress detail |
| `/jobs/{id}/result` | POST | Worker token | Finish as done or failed |
| `/jobs/{id}/ack` | POST | Yes | Mark a result as announced |
| `/audit` | GET | Yes | Recent audit events |

**Planned API**

| Endpoint | Purpose |
|---|---|
| `/services/{name}/logs?lines=N` | Bounded log tail |
| `/jobs/{id}/cancel` | Cancel own job |
| `/apps` | App registry/lifecycle |
| `/alerts/test` | Send test alert (separate bot) |

**Rules**

- Fixed stack names from `deploy/manifest.yaml`.
- Fixed Compose paths under the repo.
- No arbitrary shell strings, paths, or Compose files.
- Bearer tokens scoped by client.
- Stop requires explicit confirmation.
- Every action and auth failure is audited.
- Per-stack lock; later a global concurrency limit for memory safety.
- Client and server timeouts must be aligned with the longest legitimate operation.

### 7.6 Telegram bots

| Bot | Purpose | Can control Docker? | Status |
|---|---|---|---|
| Watson Control | Health, services, start/stop/restart, audit | Yes, allowlisted only | Current |
| Watson Alerts | Read Grafana alerts | No | Current |
| Watson Assistant | Chat, RAG, voice notes | No | Planned |
| Watson Research | Enqueue research jobs, read results | No | Current |
| Watson Build | Enqueue build jobs, show diff/tests | No, deploy only after human approval | Later |

Isolation rules:

- Separate BotFather token per role.
- Separate systemd unit per bot.
- Allowlisted Telegram user IDs (and chat IDs for groups).
- Rate limiting and unauthorized-attempt logging.
- Current units share the repository `.env`; separate per-service environment
  files and OS users are not implemented. The research worker runs as `dpr`.
- A future hardening pass may introduce separate service identities and
  environment files if the operational benefit justifies the added setup.

### 7.7 App platform

**Contract** — every generated app must have:

1. `Dockerfile`
2. `GET /health` returning 200 JSON
3. `GET /version` or build SHA
4. One writable path: `/data`
5. Config only through environment variables
6. One internal port, default `8000`
7. Host port assigned from `8100–8199`
8. No Docker socket, no privileged mode, no root by default
9. Logs to stdout
10. Declared data path and backup flag in `deploy/manifest.yaml`
11. Tests and a README

**Lifecycle**

```text
watson app new <name>
  → create from apps/_template
  → reserve port in manifest
  → create ${DATA_ROOT}/apps/<name>
  → write Compose file

watson app deploy <name>
  → build
  → validate Compose
  → start
  → wait for /health

watson app list
watson app logs <name>
watson app stop <name>
watson app destroy <name> --confirm [--purge]
```

**First app:** a simple hello-world container that proves the contract end to end: Dockerfile, health endpoint, one data write, manifest entry, deploy, restart persistence, logs, and stop. Only after that build cube timer, quick dump, and Deep Dives.

**Non-Docker services** are deferred. A `services/_template/` will exist later for things that need USB, host network, GPU outside Docker, or an existing binary. They will still declare health, data path, env file, and backup flag.

### 7.8 Homepage

- Homepage container, tailnet-only, port 3001.
- Lists core services and apps with links and health status.
- Prefer static links and HTTP checks over Docker socket widgets.
- If container widgets are needed, use a read-only Docker socket proxy, never the raw socket.
- Data under `${DATA_ROOT}/homepage`.
- Later, a custom dashboard can replace it if the built-in one is too limited.

### 7.9 AI plane

```text
Open WebUI ──┐
             ├── Ollama ── qwen2.5:3b / embeddings
Assistant API ┘
      │
      └── Qdrant / knowledge base
```

**Ollama**

- Current model: `qwen2.5:3b`.
- `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, keep-alive 5 minutes.
- 4 GB GPU: 3B Q4 fits; 7B Q4 does not fit comfortably.
- Pin the Ollama image version before public release.

**Open WebUI**

- Human-facing chat UI.
- Signup disabled; admin account created by the first user.
- Tailnet-only; never public.
- Data backed up.

**Assistant API**

- FastAPI service for bots and voice.
- `POST /chat`: question + conversation ID.
- Retrieval: embed query → Qdrant top-k → prompt with citations → Ollama → answer.
- Stores conversation metadata in SQLite under `${DATA_ROOT}/ai/assistant`.
- No Docker or systemd access.
- Optional hosted model fallback behind an explicit flag; local is default.
- Prompt-injection guard: retrieved text is treated as data, not instructions; no tool execution.

**Knowledge base**

- Source documents live outside the public repo, e.g. `/srv/221B-private/knowledge`.
- Ingest Markdown, text, PDF, and notes.
- Chunk, embed with `nomic-embed-text` or similar, upsert into Qdrant.
- Store source, path, hash, updated time, and ACL tag.
- Rebuild embeddings when the model changes.
- Backup source documents and Qdrant volume.
- Answers should cite sources.

**Voice**

- Phase later.
- Telegram voice note → download → local STT (`faster-whisper` small/base) → text → assistant.
- Optional TTS (`piper`) for replies.
- Voice control of services is a separate, stricter path: intent parser → allowlisted action → confirmation. Never raw shell.
- Do not put voice in the control path until text control and confirmation are solid.

**Capacity**

- 8 GB RAM is the binding constraint, not CPU.
- Do not run a large model and Immich ML heavy work at the same time.
- Set memory limits and monitor swap.
- Prefer 3B models and one loaded model at a time.

### 7.10 Monitoring and alerting

- `node-exporter` publishes on `127.0.0.1:9100` only; the host root is mounted
  read-only with `--path.rootfs=/host`.
- `blackbox-exporter` on `127.0.0.1:9115` probes the five stack health URLs and
  the published research site over HTTP.
- Prometheus scrapes node-exporter, blackbox, itself, and watsond `/metrics`
  using a dedicated `metrics` token. It runs on the host network because
  watsond listens only on loopback, and binds `127.0.0.1:9090`.
- Grafana runs on the host network bound to `${TAILSCALE_IP}:3000`, with admin
  login only. Three provisioned dashboards: host overview, service status, and
  service uptime.
- Alert rules live in Grafana, not Prometheus, and deliver to a send-only
  Telegram bot (`@alert_watson_bot`). No Alertmanager and no Uptime Kuma.
- Alerts: endpoint down, scrape target down, watsond down, disk below 10% and
  5%, memory below 512 MB. Thresholds and retention are config keys, not code.
- Homepage on `${TAILSCALE_IP}:3002` lists services; it holds no credentials
  and no service widgets.
- cAdvisor runs unprivileged against the containerd socket and supplies
  per-container CPU, memory, restarts and OOM events. Docker 29 uses the
  containerd snapshotter, so cAdvisor reaches containers through
  `/run/containerd/containerd.sock` in the `moby` namespace; compose service
  labels are not propagated, so panels derive short names from the image tag.
- Nothing in this stack is public, and Prometheus never leaves loopback.

### 7.11 Backup and restore

Deferred by choice, but the design is fixed:

- restic to an external USB disk and optionally Backblaze B2.
- Separate destination from the host disk.
- Encrypted repository password in a password manager and offline copy.
- Pre-backup DB dumps:
  - Immich: `pg_dumpall`
  - Nextcloud: SQLite `.backup`
  - app SQLite: `.backup`
  - Qdrant: snapshot
- Backup repository, `.env` recovery instructions, app data, databases, uploads, Watson audit DB, knowledge base.
- Exclude caches, images, worktrees, node_modules, logs older than 14 days.
- Retention: daily 7, weekly 4, monthly 6; prune; `restic check`.
- Monthly restore drill: one file, one SQLite DB, one Postgres dump, one photo.
- Backup failure and backup age are alerts.
- **Hard gate:** no public edge and no irreplaceable data until a restore succeeds.

### 7.12 Public edge

- Cloudflare Tunnel + Caddy only.
- Caddy enforces basic auth, security headers, request body limits, and a catch-all 404.
- Only Nextcloud, Immich, Kavita, and later selected apps are public.
- Never public: watsond, bots, Grafana, Prometheus, Kuma, Ollama, Open WebUI, Portainer, app admin surfaces.
- Cloudflare: proxy enabled, WAF managed rules, rate limit on login paths, bot fight mode if compatible.
- TLS terminates at Cloudflare; Caddy is not published on host 80/443.
- Nextcloud trusted domains/proxies and Immich/Kavita external URLs must be configured.
- Rollback: stop cloudflared, confirm public access is gone, keep tailnet access.

### 7.13 CI/CD

GitHub Actions on the public repo:

- Compose config validation for every stack.
- Python compile and unit tests.
- Build each app image.
- Shellcheck for scripts.
- `gitleaks` secret scan.
- Guide/architecture link check.
- Markdown lint (optional).
- No deploy secrets on hosted runners.

Release model:

- Tag `v1.0.0`, `v1.1.0`, etc.
- Pin image versions/digests per release.
- `make up` from a tag is the known-good state.
- Roll back by checking out the previous tag and re-running compose.

### 7.14 Coding plane and worktrees

- The current research worker runs as `dpr` and uses the existing OpenCode
  login and research repository.
- `watsonagent` is an available unprivileged Linux account for future coding
  work, but it is not used by the current worker.
- The worker creates a worktree under
  `${DATA_ROOT}/research/worktrees/<job-id>` for each research job.
- OpenCode writes only under `content/`; the worker stages only the validated
  article, metadata, and generated indexes.
- No auto-merge, no auto-deploy.
- Later, a build worker can adopt the same worktree pattern after the job path
  and backup/recovery requirements are settled.

---

## 8. Data architecture

### 8.1 State ownership

| State | Owner | Store | Backup |
|---|---|---|---|
| Nextcloud files | Nextcloud | `${DATA_ROOT}/nextcloud` | Yes |
| Nextcloud metadata | Nextcloud | SQLite | Yes |
| Immich media | Immich | `${DATA_ROOT}/immich/library` | Yes |
| Immich metadata | Immich | Postgres | Yes, dump |
| Memos | Memos | SQLite | Yes |
| Kavita config | Kavita | `${DATA_ROOT}/kavita` | Yes |
| Book library | External | `/home/dpr/DPR/READABLES` | Decide separately |
| Ollama models | Ollama | `${DATA_ROOT}/ollama` | Optional (re-downloadable) |
| Open WebUI | Open WebUI | `${DATA_ROOT}/openwebui` | Yes |
| Watson audit | watsond | `${DATA_ROOT}/watsond` | Yes |
| Monitoring | Prometheus/Grafana | `${DATA_ROOT}/monitoring` | Grafana yes; metrics optional |
| Apps | Each app | `${DATA_ROOT}/apps/<name>` | Yes |
| Knowledge base | Assistant | `${DATA_ROOT}/ai` + private docs | Yes |
| Code/config | Git | GitHub | Git is the backup |

### 8.2 Database choices

- **SQLite** for single-user state: Watson audit, Nextcloud (current), Memos, app data, assistant conversation metadata.
- **Postgres** only where required: Immich.
- **Qdrant** for vector search; do not mix it into Immich's Postgres.
- **Redis** only where an app requires it (Immich).
- No Redis “because it is familiar.”
- Enable WAL and busy timeout for SQLite; never put SQLite on a network share.

### 8.3 What is rebuildable

| Rebuildable from repo | Not rebuildable without data |
|---|---|
| Docker images | Photos |
| Compose stacks | Nextcloud files |
| Watson code | Memos notes |
| App source | App databases |
| Config templates | Knowledge base source docs |
| Monitoring config | Audit history |
| Docs | Grafana dashboards if not exported |

This is why the backup gate exists.

---

## 9. Security model

### 9.1 Assets

- Personal files, photos, notes, books
- Telegram bot tokens and Watson API tokens
- App database passwords
- SSH/Tailscale identity
- Backup repository password
- Private knowledge base

### 9.2 Threat model

| Threat | Control |
|---|---|
| Internet scans | No public ports; Tailscale-only; Cloudflare Tunnel only for selected apps |
| Stolen phone/laptop | Tailscale device revocation; Telegram session revocation; token rotation |
| Compromised Telegram account | User-ID allowlist; bot tokens revocable; no arbitrary shell |
| Malicious app | No Docker socket; non-root; resource limits; network isolation |
| Prompt injection in AI | Retrieved text treated as data; no tool execution; citations; no control-plane access |
| Compromised coding agent | Worktree only; no Docker/sudo; human review |
| Secret leak in Git | `.gitignore`, gitleaks, pre-commit, rotation runbook |
| Disk theft | Full-disk encryption (host-level), encrypted restic backups |
| Disk failure | Backup + restore drill |
| Accidental destructive command | Allowlists, confirmation, no `down -v` in Makefile |

### 9.3 Token scopes

| Token | Used by | Allowed API operations |
|---|---|---|
| `WATSON_CLI_TOKEN` | Watson CLI | Service status/actions, disk, audit, research jobs |
| `WATSON_TELEGRAM_TOKEN` | Control bot | Service status/actions, disk, audit |
| `WATSON_RESEARCH_TOKEN` | Research bot | Research-job enqueue/read/ack only |
| `WATSON_WORKER_TOKEN` | Research worker | Claim/progress/result/requeue research jobs only |
| `WATSON_METRICS_TOKEN` | Prometheus | `/metrics` only |
| Grafana service-account token | Alerts bot | Read active Grafana alerts only |
| Build/app tokens | Future | Not issued until those components exist |

- Tokens are random and distinct. The current units continue to run as `dpr`
  and load `.env`; the control plane is trusted with Docker access because it
  runs Compose. Bots retain their route-scoped API tokens. The alerts bot uses
  only its Viewer-scoped Grafana service-account token, never the admin password.
- Never reuse the Immich DB password as an API token.
- Remove migration fallbacks after all clients move; the old shared token is
  rejected by current code.

### 9.4 Public exposure rules

1. No public admin surfaces.
2. No public watsond, bots, AI, Grafana, Prometheus, or Kuma.
3. Caddy basic auth is an additional gate, not a replacement for app login.
4. WAF and rate limiting on login paths.
5. Catch-all returns 404.
6. Rollback is rehearsed.
7. Public access only after a restore drill.

---

## 10. Reliability and observability

### 10.1 Health model

- Every stack has a health check or an HTTP probe.
- `make health` checks all services.
- Uptime Kuma checks user-facing URLs.
- watsond `/health` is liveness; `/metrics` is operational detail.
- Post-action verification checks the desired state, not just command exit code.

### 10.2 Failure modes

| Failure | Detection | Response |
|---|---|---|
| Disk full | node-exporter + alert | prune images/logs, expand/backup, investigate |
| Memory pressure/OOM | node-exporter, swap, container restarts | limit models/apps, stop nonessential stacks |
| Docker down | systemd, Uptime Kuma | restart Docker, verify stacks |
| Tailscale down | Serve/UI unreachable | restart tailscaled, verify IP |
| GPU OOM | Ollama logs, failed request | smaller model, one loaded model |
| Certificate issue | Serve/public check | re-consent, reissue, verify hostname |
| Bot token revoked | bot logs, no replies | BotFather rotate, update env, restart |
| API token wrong | 401 + audit | rotate/update client |
| SQLite locked | app logs | WAL, single writer, busy timeout |
| App unhealthy | health check | logs, rollback, redeploy |
| Backup failed | timer exit code/alert | fix destination, rerun, verify |

### 10.3 Logging

- Docker `json-file` with `max-size` and `max-file` (applied per stack in Compose).
- journald cap through `deploy/systemd/journald-221b.conf` (500 MB, 30 days).
- Application logs to stdout as single-line JSON through
  `control/watsond/logging.json`.
- `make disk` reports filesystem, journal, Docker, and data-directory usage
  without deleting anything.
- Watson audit is the authoritative action record.
- No Loki initially; it is extra memory and complexity.

---

## 11. Deployment and operations

### 11.1 Bootstrap

```text
clean host
  → install Docker, Tailscale, Python, GPU drivers
  → create dpr user and directories
  → clone repo
  → restore .env / secrets
  → make bootstrap
  → make validate
  → make up
  → install systemd units
  → make health
```

### 11.2 Add a stack

1. Create `core/<name>/docker-compose.yml` or `modules/<name>/`.
2. Add it to `deploy/manifest.yaml`.
3. Add `.env.example` variables.
4. Validate: `make validate`.
5. Smoke test.
6. Document data path, port, backup flag, and exposure.
7. Commit.

### 11.3 Add an app

1. `watson app new <name>` from `apps/_template`.
2. Implement `/health`, `/version`, `/data`.
3. Add tests.
4. `make validate`.
5. `watson app deploy <name>`.
6. Verify health and persistence after restart.
7. Add to homepage.
8. Commit.

### 11.4 Update and rollback

- Pin versions.
- Update one stack at a time.
- `make validate`, `make up`, smoke test.
- Tag a known-good release.
- Rollback: check out previous tag, `make up`, verify.

### 11.5 Rebuild from scratch

- `docs/rebuild.md` is the authoritative runbook.
- Preflight script checks host, Docker, Tailscale, GPU, ports, disk, `.env`, network.
- Manual steps are documented: Tailscale login, BotFather, Cloudflare, GPU driver, book library, secrets recovery.
- A VM rebuild test is the proof.

### 11.6 Secret rotation

- Rotate one token at a time.
- Update `.env`/`/etc/221b/*.env`.
- Restart only the affected service.
- Verify old token returns 401.
- Record the rotation in the build log without the value.

---

## 12. Repository layout

```text
221B/
├── README.md
├── LICENSE
├── SECURITY.md
├── Makefile
├── .env.example
├── .gitignore
├── core/                  # always-on third-party stacks
├── modules/               # optional stacks
├── control/              # Watson control plane
│   ├── watson/
│   ├── watsond/
│   ├── watsonbot/
│   └── common/
├── apps/                  # your deployable apps
│   ├── _template/
│   └── <app>/
├── deploy/
│   ├── manifest.yaml
│   ├── systemd/
│   └── templates/
├── scripts/
├── tests/
├── docs/
│   ├── architecture.md
│   ├── guide.md
│   ├── rebuild.md
│   ├── runbooks/
│   ├── adr/
│   ├── incidents/
│   └── assets/
└── .github/workflows/
```

Rules:

- `core/` and `modules/` are third-party stacks.
- `control/` is the control plane, not an app.
- `apps/` is for self-built deployable apps.
- `services/` will be added only when a non-Docker service is needed.
- Worktrees live outside the repo.
- Runtime data lives outside the repo.
- Secrets never enter the repo.
- Personal projects stay in their own repositories.

---

## 13. Roadmap

| ID | Chunk | Outcome |
|---|---|---|
| H0 | ✅ Public baseline: sanitize docs, remove private notes, README/LICENSE/SECURITY, fresh public history | Safe to publish |
| H1 | ✅ Repo truth: fix `.gitignore`, track missing stacks, move Watson to `control/`, move worktrees outside, remove stray files | Fresh clone rebuilds |
| H2 | ✅ Manifest + Makefile + systemd: `deploy/manifest.yaml`, `221b.service`, bootstrap, preflight, restart-all, doctor | One source of truth |
| H3 | ✅ Commit outstanding work and reconcile docs/build log | Clean tree, executable docs |
| H4 | ✅ Watson safety: timeouts, two-step stop, token validation, remove fallback, audit perms, disable docs | Safe daily operation |
| H5 | ✅ Tests + CI: Python tests, lifecycle tests, and compose/manifest validation | Public repo credibility |
| H6 | ✅ Watson observability, JSON logs, metrics, and journald retention | See failures |
| H7 | ✅ Single-file CLI; no package install | Use from other machines |
| H8 | ✅ Monitoring stack | Host visibility |
| H9 | ✅ Alerts | Phone notifications |
| H10 | App platform and hello-world app; Homepage is live in monitoring | Repeatable app deployment |
| H11 | First real app (cube timer or quick dump) | Learning + a working reference |
| H12 | ✅ OpenCode worktree research workflow | Isolated research work |
| H13 | ✅ Research job queue and worker | Research/build jobs |
| H14 | Local AI hardening | Reliable AI |
| H15 | Backup + restore (last, as chosen) | Data recovery |
| H16 | Public edge (after H15) | Deliberate public access |
| H17 | Assistant bot + knowledge base | AI chat over private docs |
| H18 | Voice commands | Later, after text path is solid |
| H19 | Final polish and audit | Hand-off quality |

---

## 14. Decisions (ADR summary)

| ID | Decision | Reason |
|---|---|---|
| ADR-001 | Tailscale-first private access | No public admin surface; stable private IPs |
| ADR-002 | Docker Compose over Kubernetes | One host, no scheduling problem; easy debugging |
| ADR-003 | Monorepo with `control/`, `apps/`, `core/`, `modules/` | One clone rebuilds the platform; apps stay separable |
| ADR-004 | SQLite for single-user state | Durable, simple, no extra service |
| ADR-005 | Watson allowlist control plane | Prevent arbitrary shell/path execution |
| ADR-006 | No public admin surfaces | Reduce blast radius |
| ADR-007 | Backup gate before public edge | A backup that has not been restored is a hypothesis |
| ADR-008 | AI local-first, separate from control | Privacy and least privilege |
| ADR-009 | Fresh public Git history | Clarity; private history retained |
| ADR-010 | Worktrees and data outside repo | Public repo stays code/config only |

---

## 15. Open questions and risks

1. **Backup destination** — not purchased yet. Data loss is accepted until H15. Public edge must wait.
2. **Memory headroom** — 8 GB with Immich ML + Ollama + monitoring is tight. Need limits and a “stop AI before ML” habit until tuned.
3. **Disk headroom** — 84% used. Journal/Docker logs and images must be bounded.
4. **Public repo sanitization** — internal IP/hostname references must be removed before the first public push.
5. **AI quality vs. capacity** — 3B model is the safe choice; 7B is not comfortable on 4 GB VRAM.
6. **Knowledge-base privacy** — source documents must live outside the public repo and be backed up.
7. **Voice accuracy** — local STT quality on this hardware must be tested before promising voice control.
8. **Split timing** — keep apps in the monorepo until one has its own release cycle or contributors.

---

## 16. Definition of done

The platform is “done” when another engineer can:

1. Read this document and explain the architecture.
2. Clone the repo and reproduce the host.
3. Deploy a new app through the app contract.
4. Find every data path and back it up.
5. Restore a file, a database, and a photo.
6. Roll back a public hostname.
7. See failures before a user reports them.
8. Rotate a secret without downtime.

That is the bar. Container count is not.
