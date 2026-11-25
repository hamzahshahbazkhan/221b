#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
  cp .env.example .env
  chmod 600 .env
  printf 'Created .env from .env.example. Edit it before starting services.\n'
else
  chmod 600 .env
fi

# shellcheck disable=SC1091
set -a
. ./.env
set +a

: "${DATA_ROOT:?DATA_ROOT must be set in .env}"

for directory in \
  nextcloud/html nextcloud/data \
  immich/library immich/postgres \
  memos kavita ollama openwebui \
  watsond homepage apps ai/qdrant ai/assistant \
  monitoring/prometheus monitoring/grafana monitoring/homepage-config \
  monitoring/config monitoring/config/grafana-alerting; do
  mkdir -p "$DATA_ROOT/$directory"
done
chmod 700 "$DATA_ROOT/watsond"

if docker network inspect 221b-net >/dev/null 2>&1; then
  printf 'Docker network 221b-net already exists.\n'
else
  docker network create 221b-net >/dev/null
  printf 'Created Docker network 221b-net.\n'
fi

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r control/watsond/requirements.txt \
  -r control/watsonbot/requirements.txt

.venv/bin/python scripts/manifest.py validate

"$ROOT/bin/221b" render-monitoring || printf 'Could not render monitoring config; run: 221b render-monitoring\n'

if grep -q '^TAILSCALE_IP=100\.x\.y\.z$' .env; then
  printf '\nEdit .env and replace the placeholder TAILSCALE_IP and passwords.\n'
  printf 'Then run: make doctor && make validate && make up\n'
else
  printf '\nRunning compose validation...\n'
  make validate
  printf '\nNext: make doctor && make up\n'
fi
