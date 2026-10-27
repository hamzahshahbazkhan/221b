#!/usr/bin/env bash
set -euo pipefail

# Smoke-test the Ollama API without hardcoding a host address.
# Set TAILSCALE_IP in .env or export it before running.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$REPO_ROOT/.env" ]]; then
  # shellcheck disable=SC1091
  set -a
  . "$REPO_ROOT/.env"
  set +a
fi

: "${TAILSCALE_IP:?Set TAILSCALE_IP in .env or export it}"

curl -fsS "http://${TAILSCALE_IP}:11434/api/generate" \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen2.5:3b","prompt":"What is 2 plus 2? Reply with only the answer.","stream":false}'
