#!/usr/bin/env bash
set -e

PORT="${PORT:-8080}"

if [ "${USE_LEGACY_SERVER:-false}" = "true" ]; then
  exec uvicorn server:app --host 0.0.0.0 --port "$PORT"
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "$PORT"
