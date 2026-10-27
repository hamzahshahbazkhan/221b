# watson CLI

Run from `/srv/221B`:

```bash
export WATSON_CLI_TOKEN='your-cli-token'
.venv/bin/python -m control.watson.cli health
.venv/bin/python -m control.watson.cli services
.venv/bin/python -m control.watson.cli service restart memos
.venv/bin/python -m control.watson.cli service stop memos --confirm
.venv/bin/python -m control.watson.cli audit
```

Stopping is deliberately confirmation-gated. The CLI talks to `watsond` and
uses the same API authentication and allowlist.
Set `WATSOND_URL` if the daemon is not on `127.0.0.1:8765`.
