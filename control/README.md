# Control plane

This directory contains the software that operates 221B:

- `watsond/` — authenticated FastAPI daemon on `127.0.0.1:8765`
- `watson/` — command-line client
- `watsonbot/` — Telegram front end

The control plane is deliberately separate from `apps/`. It may inspect and
restart the allowlisted Compose stacks, but it is not a general-purpose remote
shell. The stack allowlist lives in `deploy/manifest.yaml`.
