# 221B — Lifecycle, Autostart, and the `221b` CLI

How the host starts, stops, and reports itself. Companion to
[guide.md](guide.md), which covers building and operating the services.

---

## 1. Who owns what

| Component | Type | Listens | Owns |
|---|---|---|---|
| `221b` | CLI | — | host lifecycle: boot, stacks, Tailscale, verification |
| `watson` | CLI | — | control-plane client: services, jobs, research |
| `watsond` | server | `127.0.0.1:8765` | tokens, audit, job queue, allowlisted Compose actions |
| `watsonbot` | Telegram bot | outbound | control commands from the phone |
| `researchbot` | Telegram bot | outbound | research jobs and results |
| `research-worker` | service | — | runs the agent, validates, commits, pushes |
| `alertsbot` | Telegram bot | outbound | answers /status from Grafana alerts |

`221b` never talks to the bots; it starts and stops them as units. `watson`
never touches Compose directly; it asks `watsond`. The research worker is not a
bot and not a server — it is a headless executor with no port and no database,
claiming jobs from `watsond`.

---

## 2. Configuration

Effective configuration is layered, later layers winning:

```text
deploy/config.conf          repository defaults, committed
/etc/221b/config.conf          optional, machine-wide
~/.config/221b/config.conf     your machine's settings
HOMELAB_<KEY>                  environment override for one run
```

`221b config` prints every value **and the file it came from**.

`221b config init` creates `~/.config/221b/config.conf` from the repository
defaults and refuses to overwrite an existing file. `221b install-units` runs it
automatically, so a host always has its own copy to edit.

### Keys

| Key | Default | Values | Meaning |
|---|---|---|---|
| `BOOT_MODE` | `script` | `script`, `systemd` | who orchestrates boot |
| `AUTOSTART_TAILSCALE` | `on` | on/off | tailnet after reboot |
| `AUTOSTART_CONTROL_PLANE` | `off` | on/off | watsond, bots, worker after reboot |
| `AUTOSTART_STACKS` | `off` | on/off | Compose stacks after reboot |
| `AUTOSTART_STACK_GROUP` | `all` | all/core | which stacks if enabled |
| `RESTART_POLICY` | `no` | Docker policy | applied to containers at `up` |
| `DEFAULT_UP_GROUP` | `all` | all/core | what bare `221b up` starts |
| `TAILSCALE_WAIT_SECONDS` | 600 | integer | address wait budget |
| `HEALTH_RETRIES` | 10 | integer | health attempts after `up` |
| `COMPOSE_TIMEOUT_SECONDS` | 600 | integer | per-stack budget |
| `CONFIRM_DOWN` | `on` | on/off | ask before stopping everything |
| `STOP_TAILSCALE_ON_DOWN` | `off` | on/off | keep the way back in |

Edit with `221b config set KEY=VALUE` (writes the user file) or directly.
`221b config check` validates without changing anything. Unknown keys and
invalid values are refused rather than silently ignored.

### Why the restart policy is in the config

Compose files use `restart: ${RESTART_POLICY:-no}`. `221b` exports the value
before talking to Compose, so one key governs all five stacks. The default `no`
means nothing restarts on its own — a crash waits for you.

---

## 3. Boot modes

### `script` (default)

One enabled unit:

```text
221b.service (enabled, oneshot)
  └─ 221b boot
       ├─ AUTOSTART_TAILSCALE=on   → start tailscaled, wait for the address
       ├─ AUTOSTART_STACKS=on      → start the configured group
       └─ AUTOSTART_CONTROL_PLANE=on → watsond, then bots and worker
```

`tailscaled`, `watsond`, `watsonbot`, `researchbot`, `research-worker` are
disabled. Nothing but `221b.service` runs at boot, so configuration and systemd
cannot disagree.

The unit executes `/srv/221B/bin/221b boot` directly and
`/usr/local/bin/221b` is a symlink to the same file, so a repository update can
never leave boot running an old copy.

### `systemd`

`221b config apply` enables units natively according to the same keys, and
`221b.service` handles only the stacks. Use this if you prefer `systemctl`
semantics. Never run both modes at once: `221b doctor` and `221b status` warn if
they detect it.

### Switching

```bash
221b config set BOOT_MODE=systemd
221b config check
221b config apply          # needs sudo
```

Switching back is the same with `script`.

---

## 4. Commands

```text
221b                      status
221b status               docker · tailscale · stacks · control plane · health
221b up [core|all|<stack>]
221b down [--yes]
221b restart <stack>
221b repair
221b logs <stack> [-f]
221b health
221b doctor
221b disk
221b config [check|apply|set K=V]
221b boot
221b tailscale on|off
221b firewall show|check|apply
221b serve
221b install-units
221b setup
221b version
221b help [command]
```

Global flags: `--dry-run` prints commands instead of running them; `--json` on
read-only commands. `221b help <command>` explains each one.

### `up`

Waits for the Tailscale address, ensures the Docker network, starts the
requested stacks, **always starts the control plane**, then prints `status`.
`AUTOSTART_CONTROL_PLANE` governs `221b boot` only — typing `up` is an explicit
request for the whole host. Idempotent: running stacks are left alone.
`--force` recreates containers, which is how a `RESTART_POLICY` change is
applied:

```bash
221b up --force
```

### `down`

Stops the control plane, then every stack. **Tailscale stays up** so you keep
your way back in. `STOP_TAILSCALE_ON_DOWN=on` changes that, and it warns first.
`CONFIRM_DOWN=on` asks for confirmation; `--yes` skips the prompt.

To stop the network deliberately:

```bash
221b tailscale off        # warns, then asks you to type "off"
```

---

## 5. Flows

### After a reboot (default config)

```text
tailscaled        up        automatic
control plane     down      manual
stacks            down      manual
```

You reach the host over the tailnet or LAN, then:

```bash
221b status
221b up
```

Expected: `stacks 6/6`, `control up`, `health 9/9`.

### One container died

```bash
221b status               # shows which stack is stopped
221b up memos             # start just that stack
```

From the phone, if the control plane is running: `/service start memos`.

### Stacks show `Up` but ports are missing

That is the detached-network-sandbox failure: Docker restarted while Tailscale
was down.

```bash
221b repair
221b status
```

### Tailscale never came up

```bash
221b tailscale on
221b status
```

If the address still does not appear, check `systemctl status tailscaled` and
`tailscale status`.

### Planned shutdown

```bash
221b down          # stacks and control plane
sudo poweroff
```

---

## 6. First run on a new host

```bash
git clone <repo> && cd 221B
./bin/221b setup           # .env, dirs, venv, network, validate
$EDITOR .env               # passwords, TAILSCALE_IP
./bin/221b doctor
./bin/221b install-units       # /usr/local/bin/221b and systemd units
./bin/221b config apply        # apply BOOT_MODE
./bin/221b up
./bin/221b serve               # once: tailscale serve for watsond
```

`221b setup` refuses to overwrite an existing `.env`.

---

## 7. Troubleshooting

| Symptom | Check |
|---|---|
| `221b: command not found` | `sudo install -m 755 bin/221b /usr/local/bin/221b` |
| `unknown stack` | `221b status`; stack names come from `deploy/manifest.yaml` |
| `tailscale: no address` | `systemctl status tailscaled`, `tailscale status` |
| `stacks` below total after `up` | `221b logs <stack>`, `make validate` |
| health below 9/9 right after `up` | wait 30 s; Immich and Open WebUI are slow to answer |
| drift warning about units | `221b config apply` |
| drift warning about restart policy | `221b up --force` |
| boot did nothing | `journalctl -u 221b.service -n 50` |
| Grafana unreachable, everything else works | `221b firewall check`; apply with `sudo 221b firewall apply` |

---

## 8. Security notes

- The CLI runs as your user; privileged actions use `systemctl` directly first
  and fall back to `sudo`.
- Stack lifecycle stays behind the same Compose allowlist as `watsond`; the CLI
  never runs arbitrary shell from user input.
- `221b down` deliberately leaves Tailscale running. Turning it off is a
  separate, confirmed command because it ends remote access.
- `RESTART_POLICY=no` means a crashed container stays down until you act. That
  is a control choice, not an oversight.
