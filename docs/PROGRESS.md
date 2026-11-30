# Progress — completed, pending, known limitations

_Last updated: 2026-11-30._

## Completed

**Backend** — 26 Django apps, 213 models, 624 API paths (OpenAPI in `docs/openapi.yaml`).
- Accounts & security: email login, JWT rotation/blacklist, revocable sessions, TOTP MFA, lockout, OTP phone verification,
  password reset without user enumeration, 16 roles × 62 permission codes, staff profiles/departments/shifts/performance.
- All 20 platforms from the specification (see [MODULES.md](MODULES.md)) with their APIs, background jobs and permissions.
- Global features: notifications (in-app/SMS/WhatsApp/email/web push, EN/SW templates), search, CSV/PDF reports, immutable
  audit log, privacy requests & retention (Kenya DPA), product engine, integration layer with encrypted secrets and
  demo/sandbox/live modes, WebSockets, Prometheus metrics, health check.
- Demo data seeder (`seed_demo`), clearly flagged `is_demo`.

**Frontend** — 84 pages, Next.js 14 + TypeScript + Tailwind, light/dark, PWA.
- 4 public websites: corporate, packages (recommender + coverage map), partner/reseller, help centre; plus status page,
  certificate verification, shared-file download and the hotspot captive portal.
- Portals: customer, account/security, admin command centre, NOC, support desk, technician, AI centre, business, partner,
  Academy (learner + instructor), Market (buyer + vendor), Community, Careers, Entertainment.

**Tests & quality** — 57 backend tests (lifecycle, payments, network, support, security, performance budgets, modules);
TypeScript strict check and production build pass; CI workflow (tests, deploy checks, migrations, OpenAPI drift, build,
Docker build).

**Infrastructure** — Dockerfiles (backend ASGI, frontend standalone, edge agent), docker-compose with Postgres, Redis,
backend, Celery worker/beat, frontend, Caddy (auto-HTTPS), FreeRADIUS, Prometheus, Grafana; `.env.example` documenting every variable.

**Appearance** — light / dark / system mode and 6 colour themes (NetPilot Blue, Savanna Green, Maasai Sunset, Jacaranda,
Indian Ocean, Rose) on every page, charts included; switcher in every header and Account → Appearance; saved per device.
Verified in Chrome: switching, persistence after reload, live system-mode following, sign-in carry-over, mobile.

**Deployment** — Render Blueprint (`render.yaml`) with a single-container image, verified locally end-to-end (routing,
HTTPS redirect, static files, login, WebSockets).

**Docs** — architecture, modules, ERD, routing, API, RBAC matrix, network & payment integration, roadmap, deployment, this file.

## Pending / not yet verified

| Item | Status |
|---|---|
| MikroTik RouterOS API against real routers | Code complete, tested in demo mode only — run the staging checklist |
| FreeRADIUS with real NAS | Config + schema provided, not run against a live router |
| Starlink edge agent on a real dish | Written against `starlink-grpc-tools`; field names may vary by dish firmware |
| M-Pesa Daraja sandbox & live | Code complete, tested with simulated callbacks only |
| SMS (Africa's Talking), WhatsApp Cloud API, SMTP, web push | Provider adapters written; need accounts/credentials to test |
| AI live mode (Anthropic API) | Adapter written; demo mode uses a labelled rule-based assistant |
| Docker images | `docker compose config` validated; images not built in the authoring environment (no Docker daemon) — CI builds them |
| Kiswahili web interface | Notifications, AI, knowledge base and course content support Kiswahili; UI labels are English only |
| Load testing at scale | Only per-request performance budgets tested |
| Penetration test, legal review of terms/privacy notices | Not done |
| Native mobile apps | Not built (PWA instead) |

## Known limitations & design decisions
- **Entertainment** is a discovery hub with deep links to licensed partners; NetPilot does not host or stream content.
- **Market** holds buyer payments until delivery confirmation inside NetPilot's books; actual vendor payouts are recorded
  but paid outside the system (no automated B2C disbursement yet).
- **Promotional credit** is not e-money and cannot be withdrawn.
- **Smart Living / Secure / Home** device control goes through adapters — demo by default; real devices need a chosen vendor
  integration (e.g. Tuya, Hikvision) or router-side policy via the approval workflow.
- **AI** forecasting is statistical (linear trend + hourly profile); churn scores are explainable rules, not a trained model.
- **Cloud** storage uses the local media volume; for production scale point it at object storage (S3-compatible) and back it up.
- Map tiles come from OpenStreetMap; heavy production use needs a tile provider.
