# Watson systemd services

These units make the current v1 persistent across terminal exits and reboots:

- `watsond.service` runs the authenticated FastAPI control daemon on localhost port 8765.
- `watsonbot.service` runs the single Telegram bot and depends on `watsond`.

They intentionally run as the existing `dpr` account because that account owns
the repository, `.env`, SQLite directory, and currently has access to the Docker
socket through the `nobody` group on this host.

Install them from `/srv/221B`:

```bash
sudo install -m 644 deploy/systemd/watsond.service /etc/systemd/system/watsond.service
sudo install -m 644 deploy/systemd/watsonbot.service /etc/systemd/system/watsonbot.service
sudo systemctl daemon-reload
sudo systemctl enable --now watsond.service
sudo systemctl enable --now watsonbot.service
```

Verify:

```bash
systemctl --no-pager --full status watsond.service watsonbot.service
curl -fsS http://127.0.0.1:8765/health
journalctl -u watsond.service -n 50 --no-pager
journalctl -u watsonbot.service -n 50 --no-pager
```

If the Docker socket group changes, replace `SupplementaryGroups=nobody` in
`watsond.service` with the group that grants the `dpr` account Docker access.
