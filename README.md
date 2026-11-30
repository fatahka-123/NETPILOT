# NetPilot

**NetPilot** is a complete operating platform for a Starlink-backhauled Internet Service Provider in Kenya — network
operations, billing and M-Pesa payments, customer self-service, support and field operations, AI assistance, and a
digital-services ecosystem (Academy, Market, Community, Careers, Entertainment, Cloud, Smart Living) — in one system.

> **Status:** feature-complete first build. All modules are implemented end-to-end (API + UI + tests). External
> integrations (M-Pesa Daraja, MikroTik, FreeRADIUS, Starlink, SMS/WhatsApp, AI) ship in **demo mode** by default —
> every simulated value is labelled in the UI — and switch to sandbox/live with real credentials.
> See [docs/PROGRESS.md](docs/PROGRESS.md) for what has and hasn't been verified against real hardware and providers.

## Stack

| Layer | Technology |
|---|---|
| API | Django 5.1, Django REST Framework, SimpleJWT, drf-spectacular (OpenAPI 3), django-filter |
| Realtime | Django Channels (WebSockets) on Redis |
| Jobs | Celery worker + beat on Redis |
| Database | PostgreSQL 16 (+ separate FreeRADIUS database) |
| Web | Next.js 14 (App Router) + TypeScript + Tailwind CSS, installable PWA, light/dark mode |
| Languages | English UI; Kiswahili for notifications (SMS/WhatsApp/email), AI assistants, knowledge base and Academy content (full UI translation pending — see PROGRESS) |
| Network | MikroTik RouterOS API (librouteros, TLS), FreeRADIUS 3.2 (SQL), Starlink edge agent (gRPC) |
| Payments | Safaricom Daraja: STK Push, STK Query, C2B, reversals |
| Ops | Docker Compose, Caddy (auto-HTTPS), Prometheus + Grafana, GitHub Actions CI |

## Quick start (local development)

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
NETPILOT_DEMO_PASSWORD='choose-a-password' python manage.py seed_demo   # optional, labelled demo data
python manage.py runserver                                               # http://localhost:8000  (API docs: /api/docs/)

# Frontend (second terminal)
cd frontend
npm install
npm run dev                                                              # http://localhost:3000
```

Without `DATABASE_URL`/`REDIS_URL` the backend uses SQLite, in-memory channels and eager Celery — fine for a laptop,
not for staging/production.

Demo logins (after `seed_demo`, all `@demo.netpilot.co.ke`, password = `NETPILOT_DEMO_PASSWORD`):
`owner`, `ops`, `noc`, `finance`, `support`, `tech`, `sales`, `admin`, `customer`, `john`, `wanjiku`, `business`,
`halima`, `vendor`, `instructor`, `partner`.

## Full stack with Docker

```bash
cp .env.example .env        # fill in passwords, secret key, domain
docker compose up -d --build
docker compose --profile network up -d      # + FreeRADIUS
docker compose --profile monitoring up -d   # + Prometheus/Grafana (write METRICS_TOKEN to infra/prometheus/metrics_token)
```

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for staging/production.

## Tests

```bash
cd backend && python -m pytest -q          # lifecycle, network, payments, support, security, performance, modules
cd frontend && npx tsc --noEmit && npm run build
```

## Repository layout

```
backend/        Django project (config/) and 26 apps (apps/*), tests/
frontend/       Next.js app: public websites, customer portal, admin, NOC, support desk, technician, AI centre,
                business, partner, hotspot captive portal, Academy, Market, Community, Careers, Entertainment
edge-agent/     Read-only on-site collector (Starlink gRPC + MikroTik usage) that pushes real metrics to the API
infra/          Caddy, FreeRADIUS, Postgres init (radius DB/schema), Prometheus, Grafana provisioning
docs/           Architecture, modules, ERD, routing, API, RBAC, network & payment integration, roadmap, progress
scripts/        gen_docs.py (regenerates RBAC.md and ERD.md from code)
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md) · [Module breakdown](docs/MODULES.md) · [Data model / ERD](docs/ERD.md)
- [Routing](docs/ROUTING.md) · [API structure](docs/API.md) · [OpenAPI spec](docs/openapi.yaml) · [RBAC matrix](docs/RBAC.md)
- [Network integration](docs/NETWORK_INTEGRATION.md) · [Payment integration](docs/PAYMENT_INTEGRATION.md)
- [Phased roadmap](docs/ROADMAP.md) · [Progress, completed & pending, known limitations](docs/PROGRESS.md) · [Deployment](docs/DEPLOYMENT.md)

## Non-negotiable rules built into the code

1. **No service without verified payment.** Activation happens only after a Daraja callback that passes token/IP checks,
   amount match, and an independent STK Query (or a finance-permissioned manual activation, which is audited).
2. **AI never changes the network on its own.** AI tools can read and *propose* configuration changes; a human with
   `network.approve` must approve, and changes record a rollback.
3. **Secrets never live in code.** Everything comes from environment variables or the Fernet-encrypted `IntegrationConfig`.
4. **Demo is always labelled.** Simulated metrics, demo payments and demo assistants carry `simulated`/`is_demo` flags
   and visible badges.
5. **Kenya Data Protection Act.** Consent capture, data-subject requests (export/erasure), retention policies, audit logs.
