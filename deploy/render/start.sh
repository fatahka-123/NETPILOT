#!/bin/sh
set -e
APP="${APP_ROOT:-/app}"
# Open the public port first (Render's port scan times out if nothing listens); Caddy returns 502 until apps are up.
caddy run --config "$APP/Caddyfile" --adapter caddyfile &
CADDY_PID=$!
cd "$APP/backend"
python manage.py migrate --noinput          # no-op on the pre-built demo database
python manage.py seed_demo --minimal        # roles & configuration (idempotent)
if [ "$SEED_DEMO" = "true" ]; then
  # Demo data only on an empty database (all rows flagged is_demo and badged in the UI).
  if python -c "import django,os;os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings');django.setup();from django.contrib.auth import get_user_model as U;raise SystemExit(0 if U().objects.filter(email='owner@demo.netpilot.co.ke').exists() else 1)"; then
    echo "Demo data already present."
  else
    python manage.py seed_demo
  fi
fi
uvicorn config.asgi:application --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips '*' &
(cd "$APP/web" && PORT=3000 HOSTNAME=127.0.0.1 node server.js) &
wait "$CADDY_PID"
