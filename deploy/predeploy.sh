#!/bin/sh
# Render preDeployCommand for the web service (render.yaml). Runs once per deploy on a separate
# instance, after the image builds and before the new web instance takes traffic. Any failure
# stops the deploy and the previous deploy keeps serving.
#   1. check the database engine and ensure the PostGIS extension (deploy/predeploy_db.py)
#   2. apply Alembic migrations
#   3. when SEED_ON_DEPLOY=1 (staging), run the idempotent offline seed
set -e
cd "$(dirname "$0")/.."
python deploy/predeploy_db.py
flask --app wsgi db upgrade
if [ "${SEED_ON_DEPLOY:-0}" = "1" ]; then
  flask --app wsgi seed
fi
