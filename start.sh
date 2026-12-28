#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ -f .env ]; then
  set -a
  source .env
  set +a
fi

PORT="${PORT:-8080}"
echo "Starting SignalPulse on http://localhost:${PORT}"
exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
