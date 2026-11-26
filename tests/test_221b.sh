#!/usr/bin/env bash
# Tests for the 221b CLI. No root, no Docker, no network.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export LIB_MODE=1
# shellcheck source=/dev/null
source "$ROOT/bin/221b"

failures=0
pass() { printf 'ok   %s\n' "$1"; }
fail() {
  printf 'FAIL %s\n' "$1"
  failures=$((failures + 1))
}
expect_contains() {
  local haystack="$1" needle="$2" name="$3"
  if [[ "$haystack" == *"$needle"* ]]; then pass "$name"; else
    fail "$name (missing: $needle)"
  fi
}

# ── help coverage ─────────────────────────────────────────────────────────────

help_output="$(cmd_help)"
for command in status up down restart repair logs health doctor disk config boot \
  tailscale serve install-units setup version help; do
  expect_contains "$help_output" "  $command" "help lists $command"
done

for topic in up down status config boot tailscale firewall; do
  if cmd_help "$topic" >/dev/null 2>&1; then pass "help topic $topic"; else fail "help topic $topic"; fi
done

if cmd_help nonsense >/dev/null 2>&1; then fail "unknown help topic rejected"; else pass "unknown help topic rejected"; fi

# ── configuration precedence ──────────────────────────────────────────────────

workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
export XDG_CONFIG_HOME="$workdir/config"

load_config
[[ "$(cfg BOOT_MODE)" == "script" ]] && pass "repo default BOOT_MODE" || fail "repo default BOOT_MODE"
[[ "$(cfg AUTOSTART_TAILSCALE)" == "on" ]] && pass "repo default tailscale" || fail "repo default tailscale"

mkdir -p "$XDG_CONFIG_HOME/221b"
printf 'BOOT_MODE=systemd\nAUTOSTART_CONTROL_PLANE=on\n' >"$XDG_CONFIG_HOME/221b/config.conf"
load_config
[[ "$(cfg BOOT_MODE)" == "systemd" ]] && pass "user config overrides repo" || fail "user config overrides repo"
[[ "$(cfg AUTOSTART_CONTROL_PLANE)" == "on" ]] && pass "user config sets control plane" || fail "user config sets control plane"
[[ "$(cfg AUTOSTART_TAILSCALE)" == "on" ]] && pass "unset keys keep repo default" || fail "unset keys keep repo default"

HOMELAB_BOOT_MODE=script load_config
[[ "$(cfg BOOT_MODE)" == "script" ]] && pass "environment overrides user config" || fail "environment overrides user config"

# ── validation ────────────────────────────────────────────────────────────────

load_config
CFG[BOOT_MODE]="nonsense"
if (validate_config) >/dev/null 2>&1; then fail "invalid BOOT_MODE rejected"; else pass "invalid BOOT_MODE rejected"; fi

load_config
CFG[AUTOSTART_TAILSCALE]="maybe"
if (validate_config) >/dev/null 2>&1; then fail "invalid on/off rejected"; else pass "invalid on/off rejected"; fi

load_config
CFG[TAILSCALE_WAIT_SECONDS]="soon"
if (validate_config) >/dev/null 2>&1; then fail "non-numeric wait rejected"; else pass "non-numeric wait rejected"; fi

load_config
CFG[RESTART_POLICY]="sometimes"
if (validate_config) >/dev/null 2>&1; then fail "invalid restart policy rejected"; else pass "invalid restart policy rejected"; fi

load_config
CFG[PROM_RETENTION_SIZE]="lots"
if (validate_config) >/dev/null 2>&1; then fail "invalid retention size rejected"; else pass "invalid retention size rejected"; fi

load_config
CFG[PROM_SCRAPE_SECONDS]="0"
if (validate_config) >/dev/null 2>&1; then fail "zero scrape interval rejected"; else pass "zero scrape interval rejected"; fi

load_config
CFG[ALERTS_ENABLED]="maybe"
if (validate_config) >/dev/null 2>&1; then fail "invalid alerts flag rejected"; else pass "invalid alerts flag rejected"; fi

load_config
CFG[PROM_RETENTION_DAYS]="0"
if (validate_config) >/dev/null 2>&1; then fail "zero retention rejected"; else pass "zero retention rejected"; fi

load_config
if (validate_config) >/dev/null 2>&1; then pass "shipped config validates"; else fail "shipped config validates"; fi

# ── stack groups ──────────────────────────────────────────────────────────────

core_stacks="$(stacks_in_group core)"
all_stacks="$(stacks_in_group all)"

expect_contains "$core_stacks" "nextcloud" "core group has nextcloud"
expect_contains "$core_stacks" "immich" "core group has immich"
if [[ "$core_stacks" == *"kavita"* ]]; then fail "core group excludes modules"; else pass "core group excludes modules"; fi
[[ "$(printf '%s\n' "$all_stacks" | wc -l | tr -d ' ')" == "6" ]] \
  && pass "all group has six stacks" || fail "all group has five stacks"

# ── dry run ───────────────────────────────────────────────────────────────────

# Pin the user config so these assertions do not depend on earlier cases.
printf 'BOOT_MODE=script\nAUTOSTART_CONTROL_PLANE=off\nAUTOSTART_STACKS=off\n' \
  >"$XDG_CONFIG_HOME/221b/config.conf"

DRY_RUN=1
up_output="$(cmd_up memos 2>&1)"
expect_contains "$up_output" "docker compose" "dry-run prints compose for up"
expect_contains "$up_output" "systemctl start watsond" "dry-run up starts the control plane"
expect_contains "$up_output" "core/memos" "dry-run targets the requested stack"
if [[ "$up_output" == *"kavita"* ]]; then fail "dry-run up <stack> stays scoped"; else pass "dry-run up <stack> stays scoped"; fi

boot_output="$(cmd_boot 2>&1)"
expect_contains "$boot_output" "boot: mode=script" "dry-run boot reads the mode"
expect_contains "$boot_output" "boot: stacks off" "dry-run boot respects AUTOSTART_STACKS=off"
expect_contains "$boot_output" "boot: control plane off" "dry-run boot respects control plane off"

# ── firewall ──────────────────────────────────────────────────────────────────

if command -v firewall-cmd >/dev/null 2>&1; then
  apply_output="$(
    DRY_RUN=1
    cmd_firewall apply 2>&1
  )"
  expect_contains "$apply_output" "firewall-cmd --permanent --zone=tailscale --add-port=3000/tcp" "dry-run firewall apply prints the port rule"
  expect_contains "$apply_output" "add-interface=tailscale0" "dry-run firewall apply binds the tailnet interface"
else
  pass "firewall tests skipped (firewall-cmd absent)"
fi

if (cmd_firewall nonsense) >/dev/null 2>&1; then
  fail "unknown firewall action rejected"
else
  pass "unknown firewall action rejected"
fi

# ── config init ───────────────────────────────────────────────────────────────

rm -f "$XDG_CONFIG_HOME/221b/config.conf"
init_output="$(cmd_config init 2>&1)"
if [[ -f "$XDG_CONFIG_HOME/221b/config.conf" ]]; then
  pass "config init creates the host file"
else
  fail "config init creates the host file"
fi
expect_contains "$(cat "$XDG_CONFIG_HOME/221b/config.conf")" "BOOT_MODE=script" "config init copies the defaults"
expect_contains "$(cmd_config init 2>&1)" "already exists" "config init is idempotent"

# ── config set ────────────────────────────────────────────────────────────────
cmd_config set RESTART_POLICY=on-failure:3 >/dev/null 2>&1
if grep -q '^RESTART_POLICY=on-failure:3$' "$XDG_CONFIG_HOME/221b/config.conf"; then
  pass "config set writes the user file"
else
  fail "config set writes the user file"
fi
load_config
[[ "$(cfg RESTART_POLICY)" == "on-failure:3" ]] && pass "config set is visible after reload" || fail "config set is visible after reload"

# ── version ───────────────────────────────────────────────────────────────────

expect_contains "$(cmd_version)" "221b 0.1.0" "version reports the CLI version"

# ── result ────────────────────────────────────────────────────────────────────

if ((failures > 0)); then
  printf '\n%d failure(s)\n' "$failures"
  exit 1
fi
printf '\nall 221b tests passed\n'
