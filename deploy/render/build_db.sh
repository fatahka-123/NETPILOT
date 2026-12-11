#!/bin/sh
# Build-time steps for deploy/render/Dockerfile. Build args (NETPILOT_FIELD_ENCRYPTION_KEY, NETPILOT_DEMO_PASSWORD,
# SEED_DEMO) arrive as environment variables. Nothing here may print their values.
set -e
cd /app/backend
DJANGO_SECRET_KEY=build-only-collectstatic-key-not-used-at-runtime-000000 python manage.py collectstatic --noinput

# Bake a migrated (and, for demos, seeded) SQLite database into the image so a free instance waking from sleep
# starts in seconds instead of re-running ~200 migrations. Ignored when DATABASE_URL points at PostgreSQL.
export DJANGO_SECRET_KEY=build-only-key-0000000000000000000000000000000000000
export DATABASE_URL=sqlite:////app/backend/db.sqlite3
export NETPILOT_FIELD_ENCRYPTION_KEY
python manage.py migrate --noinput
if [ -n "$NETPILOT_FIELD_ENCRYPTION_KEY" ]; then
  python manage.py seed_demo --minimal
  if [ "$SEED_DEMO" = "true" ] && [ -n "$NETPILOT_DEMO_PASSWORD" ]; then
    python manage.py seed_demo > /dev/null
  fi
fi

useradd --create-home netpilot
mkdir -p /app/backend/media
chown -R netpilot /app
# The web server (Caddy) keeps small lock/state files under the user's home: make sure that folder is the user's own.
mkdir -p /home/netpilot/.local/share /home/netpilot/.config
chown -R netpilot /home/netpilot
chmod +x /app/start.sh
