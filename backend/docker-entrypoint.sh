#!/bin/sh
# Jalankan migrasi database sebelum aplikasi start (idempoten). Matikan dengan RUN_MIGRATIONS=false.
set -e
if [ "${RUN_MIGRATIONS:-true}" != "false" ]; then
    echo "[entrypoint] alembic upgrade head"
    alembic upgrade head
fi
exec "$@"
