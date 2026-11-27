# watsond

The small control daemon for the homelab.

## Run locally

From `/srv/221B`:

```bash
make bootstrap
make doctor
.venv/bin/uvicorn control.watsond.app.main:app --host 127.0.0.1 --port 8765
```

Then, in another terminal:

```bash
curl http://127.0.0.1:8765/health
```

Set separate client tokens before starting the daemon. The full role table is
in the [Build & Operations Guide](../../docs/guide.md#68-jobs).

```bash
export WATSON_CLI_TOKEN='long-random-cli-token'
export WATSON_TELEGRAM_TOKEN='different-long-random-telegram-token'
export WATSON_RESEARCH_TOKEN='another-long-random-secret'
export WATSON_WORKER_TOKEN='another-long-random-secret'
export WATSON_METRICS_TOKEN='another-long-random-secret'
```

Use them for control requests:

```bash
curl -H "Authorization: Bearer $WATSON_CLI_TOKEN" \
  http://127.0.0.1:8765/services
curl -X POST -H "Authorization: Bearer $WATSON_CLI_TOKEN" \
  http://127.0.0.1:8765/services/memos/restart
curl -X POST \
  -H "Authorization: Bearer $WATSON_CLI_TOKEN" \
  -H "X-Watson-Confirm: stop memos" \
  http://127.0.0.1:8765/services/memos/stop
curl -H "Authorization: Bearer $WATSON_CLI_TOKEN" \
  http://127.0.0.1:8765/audit
```

## Stack allowlist

`watsond` does not hardcode stack names. It reads `deploy/manifest.yaml`, which
is the single source of truth shared by the Makefile, health checks, docs, and
future app deployment. A request is accepted only for a stack present in that
manifest and only for `start`, `stop`, or `restart`.

The health endpoint is public. Control requests are rejected unless a
configured bearer token is present. Audit data is stored at `WATSON_DB_PATH`.

## Observability

```bash
curl -fsS http://127.0.0.1:8765/health
curl -fsS http://127.0.0.1:8765/version
curl -fsS -H "Authorization: Bearer $WATSON_METRICS_TOKEN" \
  http://127.0.0.1:8765/metrics
```

`/health` and `/version` are public liveness/metadata endpoints. `/metrics` is
bearer-protected. The systemd unit loads `control/watsond/logging.json`, so
stdout and uvicorn access logs are single-line JSON in the journal.

