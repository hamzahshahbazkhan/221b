# systemd services

Use `221b` for host lifecycle and unit installation. It delegates unit
operations to systemd. `watsond`, Telegram bots, and the research worker use the
existing `dpr` account and `/srv/221B/.env`; no extra service account, key, or
environment-file generator is required.

`alertsbot.service` is installed with the other units but remains independently
enabled; it requires a Viewer-scoped `GRAFANA_API_TOKEN` and does not use the
Grafana administrator password.

## Install

From `/srv/221B`:

```bash
./bin/221b install-units
./bin/221b config apply
./bin/221b up
sudo systemctl enable --now alertsbot.service
```

`221b install-units` installs the checked-in units and reloads systemd.
`221b config apply` reconciles the configured boot mode. `221b up` starts the
stacks and control plane. The alerts bot is separate from that lifecycle.

## Verify

```bash
systemctl --no-pager --full status 221b.service watsond.service \
  watsonbot.service researchbot.service research-worker.service alertsbot.service
curl -fsS http://127.0.0.1:8765/health
journalctl -u watsond.service -n 50 --no-pager
make doctor
make health
```

After pulling code changes:

```bash
./bin/221b install-units
./bin/221b config apply
sudo systemctl restart watsond.service research-worker.service
```

`221b` installs and reconciles units. Restart only services whose code changed;
the host CLI does not currently provide a targeted service-restart command.

## Log retention

`watsond` writes single-line JSON to the journal. The repository includes a
journald drop-in that caps the journal at 500 MB and 30 days:

```bash
sudo install -d /etc/systemd/journald.conf.d
sudo install -m 644 deploy/systemd/journald-221b.conf \
  /etc/systemd/journald.conf.d/221b.conf
sudo systemctl restart systemd-journald
sudo journalctl --vacuum-size=500M
```

Compose stacks use bounded `json-file` logging. Existing containers adopt the
new limits when they are recreated by `make up` or a stack restart. Check
current usage with `make disk`.

## Upgrading a v1 host

The control plane moved from `apps/` to `control/`. The running v1 host keeps
temporary compatibility symlinks under `apps/` until the units above are
reinstalled. After installing the new units, remove those symlinks and restart
the units.

If `WATSON_DB_PATH` points at `/srv/221B-data/watsond/watsond.db`, copy the
existing database before restarting:

```bash
mkdir -p /srv/221B-data/watsond
.venv/bin/python - <<'PY'
import sqlite3
src = sqlite3.connect("/srv/221B/data/watsond.db")
dst = sqlite3.connect("/srv/221B-data/watsond/watsond.db")
src.backup(dst)
dst.close()
src.close()
PY
chmod 700 /srv/221B-data/watsond
```

Then update `WATSON_DB_PATH` in `.env`, reinstall the unit, and restart
`watsond.service`.

If the Docker socket group changes, replace `SupplementaryGroups=nobody` in
`watsond.service` with the group that grants the `dpr` account Docker access.
