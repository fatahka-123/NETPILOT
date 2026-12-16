#!/bin/sh
set -e
APP="${APP_ROOT:-/app}"
# Fewer memory pools per process: stops the slow memory creep of long-running Python/Node processes (glibc).
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
# Open the public port first (Render's port scan times out if nothing listens); Caddy returns 502 until apps are up.
caddy run --config "$APP/Caddyfile" --adapter caddyfile &
CADDY_PID=$!
cd "$APP/backend"
python manage.py migrate --noinput          # no-op on the pre-built demo database
python manage.py seed_demo --minimal        # roles & configuration (idempotent)
if [ "$NETPILOT_LIVE" = "true" ]; then
  # Live system: never load demo data, and keep the demo accounts (public passwords) switched off.
  python -c "import django,os;os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings');django.setup();from apps.core.live import lock_demo_accounts;print('Demo accounts switched off:', lock_demo_accounts())"
elif [ "$SEED_DEMO" = "true" ]; then
  # Demo data only on an empty database (all rows flagged is_demo and badged in the UI).
  if python -c "import django,os;os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings');django.setup();from django.contrib.auth import get_user_model as U;raise SystemExit(0 if U().objects.filter(email='owner@demo.netpilot.co.ke').exists() else 1)"; then
    echo "Demo data already present."
  else
    python manage.py seed_demo
  fi
fi
# Demo accounts share one password: switched off on the real server (NETPILOT_DEMO_ACCOUNTS=true turns them back on).
python -c "import django,os;os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings');django.setup();from apps.core.live import demo_accounts_off,lock_demo_accounts;print('Demo accounts:', 'switched off (%d locked now)' % lock_demo_accounts() if demo_accounts_off() else 'allowed')"
python manage.py ensure_admin              # owner account from NETPILOT_ADMIN_* (recreated each boot)
python manage.py ensure_accounts           # real portal accounts from NETPILOT_ACCOUNTS (recreated each boot)
# Sign-in self-check (passwords never printed): confirms the accounts handed out actually work.
python - <<'PY' || true
import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings"); django.setup()
from django.contrib.auth import authenticate
for label, email, pw in (("owner", os.environ.get("NETPILOT_ADMIN_EMAIL", ""), os.environ.get("NETPILOT_ADMIN_PASSWORD", "")),
                         ("demo", "owner@demo.netpilot.co.ke", os.environ.get("NETPILOT_DEMO_PASSWORD", ""))):
    if label == "demo":
        from apps.core.live import demo_accounts_off
        if demo_accounts_off():
            print("Sign-in self-check [demo]: skipped (demo accounts are switched off)")
            continue
    if email and pw:
        print(f"Sign-in self-check [{label}]: {'OK' if authenticate(email=email, password=pw) else 'FAILED'}")
import json
try:
    accts = json.loads(os.environ.get("NETPILOT_ACCOUNTS") or "[]")
except ValueError:
    accts = []
if accts:
    bad = [a.get("email") for a in accts if not authenticate(email=str(a.get("email", "")).lower(), password=a.get("password", ""))]
    print(f"Sign-in self-check [portal accounts]: {len(accts) - len(bad)}/{len(accts)} OK" + (f" — FAILED: {bad}" if bad else ""))
PY
# No Celery worker here: run the periodic jobs (payment reconciliation, activation retries, expiries, reminders,
# notifications) in-process. Restarted automatically if it ever stops.
if [ -z "$REDIS_URL" ]; then
  NETPILOT_SCHEDULER_SKIP="${NETPILOT_SCHEDULER_SKIP:-smart-automations}" \
    sh -c 'while true; do python manage.py run_scheduler; echo "scheduler stopped; restarting in 10s"; sleep 10; done' &
fi
uvicorn config.asgi:application --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips '*' &
(cd "$APP/web" && PORT=3000 HOSTNAME=127.0.0.1 node server.js) &
# Warm-up: open the heaviest pages once (as the owner, inside this server) so the first real visitor after a
# deploy doesn't wait several seconds while code and database connections load.
(python - <<'PY'
import os, time, urllib.request
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
from rest_framework_simplejwt.tokens import RefreshToken
from apps.accounts.models import User

email = (os.environ.get("NETPILOT_ADMIN_EMAIL") or "").lower()
user = User.objects.filter(email=email).first() or User.objects.filter(is_superuser=True, is_active=True).first()
for _ in range(60):  # wait for the API to come up
    try:
        urllib.request.urlopen("http://127.0.0.1:8000/health/", timeout=3)
        break
    except Exception:
        time.sleep(2)
start, ok = time.time(), 0
pages = ["/api/v1/ops/insights/dashboard/", "/api/v1/ops/reports/dashboard/", "/api/v1/analytics/executive/",
         "/api/v1/core/security-alerts/summary/", "/api/v1/ops/insights/analytics/", "/api/v1/notifications/inbox/unread_count/"]
# Look like a request that came through Caddy (secure, for the public address), or Django redirects it to https.
headers = {"X-Forwarded-Proto": "https", "Host": os.environ.get("RENDER_EXTERNAL_HOSTNAME") or "localhost"}
if user:
    headers["Authorization"] = f"Bearer {RefreshToken.for_user(user).access_token}"
problem = ""
for path in pages:
    try:
        urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8000" + path, headers=headers), timeout=30)
        ok += 1
    except Exception as e:
        problem = problem or f" (first problem: {path} {getattr(e, 'code', '') or e})"
for path in ["/login", "/admin", "/portal"]:
    try:
        urllib.request.urlopen("http://127.0.0.1:3000" + path, timeout=30)
    except Exception:
        pass
print(f"Warm-up: {ok}/{len(pages)} pages ready in {time.time() - start:.1f}s{problem}")
PY
) &
# Optional (MPESA_SELFTEST=1): once the site is up, check that Safaricom's confirmations reach it. Off by default so
# frequent restarts don't use up Safaricom's sandbox request limit.
if [ "$MPESA_SELFTEST" = "1" ]; then (sleep 90 && python manage.py mpesa_selftest) & fi
wait "$CADDY_PID"
