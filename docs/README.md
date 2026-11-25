# 221B Documentation

| Document | Description |
|---|---|
| [Architecture](architecture.md) | Complete system design: access, control, services, apps, AI, data, security, operations, recovery |
| [Build & Operations Guide](guide.md) | Canonical end-to-end build, verify, operate, and rebuild guide |
| [Lifecycle & Autostart](lifecycle.md) | `221b` CLI, configuration, boot modes, and recovery flows |
| [Build Log](221B-build-log.md) | Human record of what was built, what broke, and what remains |

## Planned documentation

- `rebuild.md` — bare-metal recovery runbook
- `runbooks/` — restore, rotate a secret, add a service, deploy an app, disk-full response
- `adr/` — architecture decision records
- `incidents/` — real failures with timeline, cause, fix, and prevention
- `assets/` — diagrams and sanitized screenshots

## Legacy

The HTML guides are superseded. They are no longer stored in the repository and
live outside it, under `/srv/221B-data/archive/legacy-html/`, for local
reference only. They must not be treated as the current source of truth.
