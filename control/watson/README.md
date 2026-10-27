# watson CLI

The client is one stdlib-only file. No install is required.

On the laptop:

```bash
mkdir -p ~/.local/bin
install -m 755 control/watson/cli.py ~/.local/bin/watson
```

If the repo is on the server and not on the laptop:

```bash
scp <server>:/srv/221B/control/watson/cli.py ~/.local/bin/watson
chmod +x ~/.local/bin/watson
```

Then:

```bash
export WATSOND_URL='https://<serve-hostname>'
read -rsp 'Watson CLI token: ' WATSON_CLI_TOKEN; echo
export WATSON_CLI_TOKEN

watson health
watson services
watson service restart memos
watson audit
```

Stopping is deliberately confirmation-gated:

```bash
watson service stop memos --confirm
```

The CLI talks to `watsond` and uses the same API authentication and allowlist.
Set `WATSOND_URL` if the daemon is not on `127.0.0.1:8765`.

Run it directly from the repo without copying:

```bash
python control/watson/cli.py health
```
