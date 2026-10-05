#!/bin/sh
# Container entrypoint: apply migrations, seed (no-op in production), then exec the command.
set -e
if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
  flask --app wsgi db upgrade
  flask --app wsgi seed || true
fi
exec "$@"
