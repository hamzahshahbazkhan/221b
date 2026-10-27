# watson CLI

`watson` is one stdlib-only Python file. No package install is required.

Full runbook: [CLI from a laptop](../../docs/guide.md#64-cli-from-a-laptop).

## Quick start

Install Tailscale for the laptop's OS, sign in, and verify the private route:

```bash
tailscale status
curl -fsS https://<serve-hostname>/health
```

Copy the client if the repository is on the laptop:

```bash
mkdir -p ~/.local/bin
install -m 755 control/watson/cli.py ~/.local/bin/watson
```

If the repository is only on the server:

```bash
mkdir -p ~/.local/bin
scp <server>:/srv/221B/control/watson/cli.py ~/.local/bin/watson
chmod +x ~/.local/bin/watson
```

Make sure `~/.local/bin` is on `PATH`:

```bash
command -v watson
# If empty:
export PATH="$HOME/.local/bin:$PATH"
```

Configure the server URL and the server's `WATSON_CLI_TOKEN` (from
`/srv/221B/.env`, stored in a password manager; do not copy `.env`):

```bash
export WATSOND_URL='https://<serve-hostname>'
read -rsp 'Watson CLI token: ' WATSON_CLI_TOKEN; echo
export WATSON_CLI_TOKEN

watson health
watson services
watson audit --limit 10
watson service restart memos
```

Stopping is deliberately confirmation-gated:

```bash
watson service stop memos --confirm
```

Run it directly from the repository without copying:

```bash
python control/watson/cli.py health
```

The CLI talks to `watsond` and uses the same API authentication and allowlist.
Set `WATSOND_URL` if the daemon is not on `127.0.0.1:8765`.
