#!/bin/sh
set -eu

if [ -n "${REDIS_DATABASE:-}" ]; then
  export REDIS_URL="${REDIS_URL%/}/${REDIS_DATABASE}"
fi

exec uvicorn app.main:create_app --factory --host 0.0.0.0 \
  --port "${PORT:-8000}" --no-access-log --no-proxy-headers
