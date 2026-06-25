#!/usr/bin/env bash
# Run DB migrations, then start the API. Alembic reads the URL from DATABASE_URL.
set -euo pipefail

cd /app/backend-core
echo "[entrypoint] running alembic migrations..."
alembic upgrade head

echo "[entrypoint] starting uvicorn..."
exec uvicorn backend.main:app --host 0.0.0.0 --port 8000
