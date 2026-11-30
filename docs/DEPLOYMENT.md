# Deployment (staging & production)

## Server
Ubuntu 22.04/24.04 LTS, 4 vCPU / 8 GB RAM / 100 GB SSD to start (Nairobi or Johannesburg region for latency), Docker Engine +
Compose plugin, firewall allowing 22 (restricted), 80, 443 and — if FreeRADIUS runs here — UDP 1812/1813 from router
management IPs only. Keep management access for routers on a VPN (WireGuard) between the server and sites.

## Steps
```bash
git clone https://github.com/<you>/netpilot.git && cd netpilot
cp .env.example .env
#   NETPILOT_ENV=staging|production, DJANGO_SECRET_KEY, NETPILOT_FIELD_ENCRYPTION_KEY, NETPILOT_DOMAIN,
#   DJANGO_ALLOWED_HOSTS, CORS_ALLOWED_ORIGINS, CSRF_TRUSTED_ORIGINS, PUBLIC_SITE_URL, POSTGRES_PASSWORD,
#   RADIUS_DB_PASSWORD, RADIUS_NAS_SECRET, GRAFANA_ADMIN_PASSWORD, METRICS_TOKEN, provider modes/credentials
printf '%s' "$METRICS_TOKEN" > infra/prometheus/metrics_token
docker compose up -d --build
docker compose exec backend python manage.py createsuperuser
docker compose --profile network --profile monitoring up -d      # when ready
```
Staging may run `seed_demo`; **production must not** (demo rows are flagged but should never mix with real customers).

## Staging vs production
| | Staging | Production |
|---|---|---|
| Domain | `staging.<domain>` | `<domain>` |
| `NETPILOT_ENV` | `staging` | `production` |
| M-Pesa | `sandbox` | `live` |
| Network | lab router + one test site | all sites |
| Data | demo + test accounts | real only |
| Access | IP-restricted or basic-auth in Caddy | public |

Both enforce HTTPS, secure cookies, HSTS and `check --deploy`.

## Backups
- Postgres: nightly `pg_dump` of `netpilot` and `radius` to off-site storage, 30-day retention; test a restore monthly.
- Media volume (uploads, Cloud files): nightly sync to object storage.
- `.env` and `NETPILOT_FIELD_ENCRYPTION_KEY` in a password manager — without the key, stored integration secrets can't be decrypted.

## Updates
`git pull && docker compose up -d --build` (migrations run on backend start). Roll back by checking out the previous tag and
rebuilding; take a DB dump before every release with migrations.

## Monitoring
Grafana (`127.0.0.1:3001`, reach via SSH tunnel) ships a NetPilot operations dashboard from `/metrics/`. Add uptime checks on
`https://<domain>/health/` and set `SENTRY_DSN` for error tracking.
