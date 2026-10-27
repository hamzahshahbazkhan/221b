# watsond

The small control daemon for the homelab.

## Run locally

From `/srv/221B`:

```bash
.venv/bin/uvicorn control.watsond.app.main:app --host 127.0.0.1 --port 8765
```

Then, in another terminal:

```bash
curl http://127.0.0.1:8765/health
```

The first version has health plus fixed, allowlisted Compose operations:

Set separate client tokens before starting the daemon:

```bash
export WATSON_CLI_TOKEN='long-random-cli-token'
export WATSON_TELEGRAM_TOKEN='different-long-random-telegram-token'
```

Then use it for control requests:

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

Only `nextcloud`, `immich`, `memos`, `kavita`, and `local_ai` are accepted.
The health endpoint remains public. Control requests are rejected unless the
configured bearer token is present. Audit data is stored in `data/watsond.db`.
