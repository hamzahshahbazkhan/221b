#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -f .env ]]; then
  # shellcheck disable=SC1091
  set -a
  . ./.env
  set +a
fi

DATA_ROOT="${DATA_ROOT:-/srv/221B-data}"

printf '%s\n' '== filesystems =='
df -h "$ROOT" "$DATA_ROOT" /var/lib/docker 2>/dev/null || true

printf '\n%s\n' '== journal =='
journalctl --disk-usage 2>/dev/null || true

printf '\n%s\n' '== docker usage =='
docker system df 2>/dev/null || true

printf '\n%s\n' '== largest data directories =='
du -sh "$DATA_ROOT"/* 2>/dev/null | sort -h | tail -15 || true

printf '\n%s\n' '== containers =='
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' 2>/dev/null || true
