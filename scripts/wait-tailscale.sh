#!/usr/bin/env bash
# Wait until the Tailscale IPv4 address from .env is assigned to a local
# interface. Docker cannot bind a published port until the address exists,
# even when that address is static and unchanged across boots.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
attempts="${WAIT_TAILSCALE_ATTEMPTS:-60}"
interval="${WAIT_TAILSCALE_INTERVAL:-2}"

if [ ! -f "$root/.env" ]; then
  echo "ERROR: $root/.env is missing; run make bootstrap" >&2
  exit 1
fi

ip="$(sed -n 's/^TAILSCALE_IP=//p' "$root/.env" | tr -d "\"' ")"

if [ -z "$ip" ]; then
  echo "ERROR: TAILSCALE_IP is not set in $root/.env" >&2
  exit 1
fi

for _ in $(seq 1 "$attempts"); do
  if ip -4 -o addr show 2>/dev/null | grep -Fqw "$ip"; then
    exit 0
  fi
  sleep "$interval"
done

echo "ERROR: $ip not assigned after $((attempts * interval))s; is Tailscale up?" >&2
exit 1
