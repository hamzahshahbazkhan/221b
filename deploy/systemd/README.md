# systemd services

The repository owns three units:

- `221b.service` starts every stack in `deploy/manifest.yaml` at boot.
- `watsond.service` runs the authenticated FastAPI control daemon on
  `127.0.0.1:8765`.
- `watsonbot.service` runs the single Telegram bot and depends on `watsond`.

The Watson units run as the existing `dpr` account because that account owns
the repository, `.env`, and the SQLite directory, and has Docker access through
the host's Docker group.

## Install

From `/srv/221B`:

```bash
sudo install -m 644 deploy/systemd/221b.service /etc/systemd/system/221b.service
sudo install -m 644 deploy/systemd/watsond.service /etc/systemd/system/watsond.service
sudo install -m 644 deploy/systemd/watsonbot.service /etc/systemd/system/watsonbot.service
sudo systemctl daemon-reload
sudo systemctl enable --now 221b.service
sudo systemctl enable --now watsond.service
sudo systemctl enable --now watsonbot.service
```

## Verify

```bash
systemctl --no-pager --full status 221b.service watsond.service watsonbot.service
curl -fsS http://127.0.0.1:8765/health
journalctl -u watsond.service -n 50 --no-pager
journalctl -u watsonbot.service -n 50 --no-pager
make doctor
make health
```

After pulling code changes:

```bash
sudo systemctl daemon-reload
sudo systemctl restart watsond.service watsonbot.service
```

`systemctl enable --now` does not restart an already-active unit. Use
`restart` when deploying new code.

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
