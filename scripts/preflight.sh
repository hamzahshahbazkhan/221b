#!/usr/bin/env bash
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PASS=0
FAIL=0
WARN=0

ok()   { printf 'PASS %s\n' "$*"; PASS=$((PASS + 1)); }
bad()  { printf 'FAIL %s\n' "$*" >&2; FAIL=$((FAIL + 1)); }
warn() { printf 'WARN %s\n' "$*"; WARN=$((WARN + 1)); }

need() {
  if command -v "$1" >/dev/null 2>&1; then
    ok "command available: $1"
  else
    bad "missing command: $1"
  fi
}

need docker
need git
need curl
need python3
need tailscale

if [[ -f .env ]]; then
  ok ".env exists"
  mode="$(stat -c '%a' .env 2>/dev/null || echo unknown)"
  if [[ "$mode" == "600" ]]; then
    ok ".env mode is 600"
  else
    bad ".env mode is $mode; run: chmod 600 .env"
  fi
  # shellcheck disable=SC1091
  set -a
  . ./.env
  set +a
else
  bad ".env is missing; run: make bootstrap"
fi

for var in DATA_ROOT TAILSCALE_IP TZ PUID PGID NEXTCLOUD_ADMIN_PASSWORD \
           IMMICH_DB_PASSWORD KAVITA_TOKEN_KEY WATSON_CLI_TOKEN \
           WATSON_TELEGRAM_TOKEN WATSON_RESEARCH_TOKEN WATSON_WORKER_TOKEN \
           WATSON_METRICS_TOKEN WATSON_DB_PATH TELEGRAM_BOT_TOKEN \
           TELEGRAM_ALLOWED_USER_IDS; do
  if [[ -n "${!var:-}" ]]; then
    ok "environment variable set: $var"
  else
    bad "environment variable missing or empty: $var"
  fi
done

token_names=(WATSON_CLI_TOKEN WATSON_TELEGRAM_TOKEN WATSON_RESEARCH_TOKEN WATSON_WORKER_TOKEN WATSON_METRICS_TOKEN)
duplicates=0
for ((i = 0; i < ${#token_names[@]}; i++)); do
  for ((j = i + 1; j < ${#token_names[@]}; j++)); do
    first="${token_names[i]}"
    second="${token_names[j]}"
    if [[ -n "${!first:-}" && "${!first}" == "${!second:-}" ]]; then
      bad "$first and $second must differ"
      duplicates=1
    fi
  done
done
if [[ "$duplicates" -eq 0 ]]; then
  ok "Watson client tokens are distinct"
fi
if [[ -n "${WATSON_API_TOKEN:-}" ]]; then
  warn "legacy WATSON_API_TOKEN is set but no longer accepted; remove it from .env"
fi

if [[ -f deploy/manifest.yaml ]]; then
  ok "deploy/manifest.yaml exists"
else
  bad "deploy/manifest.yaml is missing"
fi

if docker info >/dev/null 2>&1; then
  ok "Docker daemon is reachable"
else
  bad "Docker daemon is not reachable"
fi

if docker compose version >/dev/null 2>&1; then
  ok "Docker Compose plugin is available"
else
  bad "Docker Compose plugin is not available"
fi

if docker network inspect 221b-net >/dev/null 2>&1; then
  ok "Docker network 221b-net exists"
else
  warn "Docker network 221b-net is missing; run: make network"
fi

if tailscale ip -4 >/dev/null 2>&1; then
  ok "Tailscale is up"
else
  bad "Tailscale is not up or not installed"
fi

if [[ -n "${DATA_ROOT:-}" ]]; then
  if [[ -d "$DATA_ROOT" && -w "$DATA_ROOT" ]]; then
    ok "DATA_ROOT exists and is writable"
  else
    bad "DATA_ROOT is missing or not writable: $DATA_ROOT"
  fi
  free_kb="$(df -Pk "$DATA_ROOT" 2>/dev/null | awk 'NR==2 {print $4}')"
  if [[ -n "$free_kb" && "$free_kb" -gt 10485760 ]]; then
    ok "at least 10 GiB free under DATA_ROOT"
  else
    bad "less than 10 GiB free under DATA_ROOT"
  fi
fi

if [[ -n "${WATSON_DB_PATH:-}" ]]; then
  db_parent="$(dirname "$WATSON_DB_PATH")"
  if [[ -d "$db_parent" && -w "$db_parent" ]]; then
    ok "Watson database directory exists and is writable"
  else
    warn "Watson database directory is missing; create it during migration: $db_parent"
  fi
fi

journal_usage="$(journalctl --disk-usage 2>/dev/null || true)"
if [[ "$journal_usage" =~ ([0-9]+([.][0-9]+)?)G ]]; then
  journal_gb="${BASH_REMATCH[1]}"
  if awk "BEGIN {exit !($journal_gb >= 1.5)}"; then
    warn "systemd journal is ${journal_gb}G; install deploy/systemd/journald-221b.conf and vacuum"
  fi
fi

for unit in docker.service tailscaled.service; do
  if systemctl is-active --quiet "$unit" 2>/dev/null; then
    ok "systemd unit active: $unit"
  else
    bad "systemd unit not active: $unit"
  fi
done

for unit in 221b.service watsond.service watsonbot.service; do
  if systemctl is-active --quiet "$unit" 2>/dev/null; then
    ok "systemd unit active: $unit"
  else
    warn "systemd unit not active: $unit"
  fi
done

# Tailnet firewall policy: the tailnet zone is the exposure boundary for
# host-networked services such as Grafana. Docker-published ports bypass it.
if command -v firewall-cmd >/dev/null 2>&1; then
  if [[ "$(systemctl is-active firewalld 2>/dev/null || true)" == "active" ]]; then
    tailnet_zone="$(firewall-cmd --get-zone-of-interface=tailscale0 2>/dev/null || true)"
    if [[ "$tailnet_zone" == "tailscale" ]]; then
      ok "firewall: tailscale0 is in the tailscale zone"
    else
      bad "firewall: tailscale0 is in zone '${tailnet_zone:-none}'; run: sudo 221b firewall apply"
    fi
    for tailnet_port in 3000/tcp 443/tcp; do
      if firewall-cmd --zone=tailscale --query-port="$tailnet_port" >/dev/null 2>&1; then
        ok "firewall: ${tailnet_port%/*} open on the tailnet"
      else
        bad "firewall: ${tailnet_port%/*} closed on the tailnet; run: sudo 221b firewall apply"
      fi
    done
    if firewall-cmd --zone=tailscale --query-service=ssh >/dev/null 2>&1; then
      ok "firewall: ssh open on the tailnet"
    else
      bad "firewall: ssh closed on the tailnet; run: sudo 221b firewall apply"
    fi
  else
    warn "firewalld is not active; tailnet zone checks skipped"
  fi
fi

printf '\npreflight: %d passed, %d failed, %d warnings\n' "$PASS" "$FAIL" "$WARN"
[[ "$FAIL" -eq 0 ]]
