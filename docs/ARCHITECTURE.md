# Architecture

## System context

```mermaid
flowchart LR
  subgraph Users
    C[Customers<br/>web / PWA / captive portal]
    S[Staff<br/>admin, NOC, support, technicians]
    P[Partners, vendors,<br/>instructors, employers]
  end
  subgraph NetPilot["NetPilot platform (Docker)"]
    CADDY[Caddy<br/>HTTPS reverse proxy]
    FE[Next.js frontend]
    API[Django + DRF + Channels<br/>ASGI / uvicorn]
    W[Celery worker]
    B[Celery beat]
    PG[(PostgreSQL<br/>netpilot)]
    RDB[(PostgreSQL<br/>radius)]
    R[(Redis)]
    RAD[FreeRADIUS]
    PROM[Prometheus] --> GRAF[Grafana]
  end
  subgraph Sites["Field sites"]
    MT[MikroTik routers<br/>PPPoE / hotspot]
    SL[Starlink terminals]
    AG[Edge agent]
  end
  EXT1[Safaricom Daraja]
  EXT2[Africa's Talking SMS<br/>WhatsApp Cloud · SMTP]
  EXT3[Anthropic API]

  C & S & P --> CADDY
  CADDY -->|/| FE
  CADDY -->|/api /ws /media| API
  API <--> PG
  API <--> R
  W <--> R
  B --> R
  W <--> PG
  API -->|RouterOS API TLS 8729| MT
  API -->|SQL| RDB
  RAD --> RDB
  MT -->|RADIUS 1812/1813| RAD
  AG -->|reads gRPC| SL
  AG -->|reads API| MT
  AG -->|POST /api/v1/network/ingest| CADDY
  API <-->|STK Push / Query / C2B| EXT1
  EXT1 -->|callbacks /api/v1/payments/mpesa/callback/...| CADDY
  W --> EXT2
  API --> EXT3
  PROM -->|/metrics bearer| API
```

## Backend

- **One Django project, 26 apps**, each mounted automatically at `/api/v1/<app>/` (`config/urls.py`). Apps:
  `core, accounts, customers, catalog, subscriptions, network, payments, notifications, support, ai, quality, coverage,
  hotspot, partners, rewards, business, home, secure, academy, market, community, careers, entertainment, cloud,
  smartliving, analytics`.
- **`NetPilotViewSet`** (`apps/core/api.py`) is the base for every resource. It declares `module`, `view_code`,
  `manage_code`, `owner_field`, `owner_actions`, `public_actions`, and implements:
  permission-code checks (RBAC), owner scoping for customer-facing roles, public read actions, and automatic audit logging
  of create/update/delete.
- **RBAC** (`apps/accounts/rbac.py`): 16 roles × 62 permission codes with wildcards; per-user `extra_permissions`;
  role permissions cached on the `Role` model and editable at runtime. See [RBAC.md](RBAC.md).
- **Auth**: email + password, JWT access (15 min) / refresh (7 days) with rotation and blacklist, server-side
  `UserSession` table (revocable sessions list in Account → Security), TOTP MFA (required by policy for staff roles
  that set it), lockout after 5 failures for 15 min, hashed one-time codes for phone verification and password reset,
  login history.
- **Audit**: immutable `AuditLog` (no update/delete through ORM or API), exportable; integration calls logged in
  `IntegrationLog` with secrets redacted.
- **Integrations** (`apps/core/integrations.py`): every external provider has a mode — `disabled | demo | sandbox | live` —
  from env or `IntegrationConfig` (secrets Fernet-encrypted with `NETPILOT_FIELD_ENCRYPTION_KEY`). `logged_call` wraps
  each call with timing, redaction and error capture. Admin → Settings → Integrations has a "Test connection" action.
- **Async**: Celery beat runs expirations/grace/auto-renew, renewal reminders, router polling (or demo metrics), SLA
  escalation, preventive maintenance work orders, smart-home automations, recurring invoices, reconciliation retries,
  credit expiry and job alerts.
- **Realtime**: Channels WebSocket endpoints `ws/noc/` (staff with `network.view`) and `ws/me/` (per-user events: payment
  status, ticket replies, notifications). JWT is passed as `?token=` and validated by custom middleware.
- **Files**: uploads validated by extension **and** magic bytes, size-limited (`NETPILOT_MAX_UPLOAD_MB`), stored under
  `MEDIA_ROOT`; NetPilot Cloud stores versioned, per-account files with quota accounting and access logs.
- **Reports**: every list endpoint that supports export returns CSV or PDF (`?format_type=pdf`) via `apps/core/reports.py`.
- **OpenAPI**: `docs/openapi.yaml` (generated, checked in CI), live docs at `/api/docs/` and `/api/redoc/`.
- **Observability**: `/health/` (DB check), `/metrics/` (Prometheus, bearer token), structured logs, optional Sentry.

## Frontend

- Next.js 14 App Router, TypeScript, Tailwind (navy `#0B1F4D`, electric blue `#1E7BFF`, charcoal), light/dark,
  installable PWA (manifest + service worker), system fonts (no third-party font requests).
- `src/lib/api.ts` — fetch wrapper with JWT refresh, typed errors, file upload/download helpers.
- `src/lib/auth.tsx` — session context, `can(code)` mirroring server RBAC, `homeFor(user)` role landing pages.
- `src/components/AppShell.tsx` — portal chrome with permission-gated navigation, global search, notifications bell,
  theme toggle; `allow()` guard per portal.
- `src/components/ResourcePage.tsx` — generic list/search/filter/paginate/create/edit/delete/export/row-actions screen
  used by most back-office pages, so every portal is wired to the real API rather than mock data.
- `PaymentFlow` (STK + polling + demo simulate), `AssistantChat`, `Charts` (recharts), `CoverageMap` (Leaflet/OSM),
  `TabbedPage`, `EcosystemShell`.
- In development Next rewrites `/api` and `/media` to Django; in Docker, Caddy routes by path on one origin.

## Key flows

### Subscribe → pay → activate

```mermaid
sequenceDiagram
  participant U as Customer
  participant FE as Portal
  participant API
  participant D as Daraja
  participant N as Network (MikroTik/RADIUS)
  U->>FE: choose package
  FE->>API: POST /subscriptions/subscriptions/subscribe/
  API-->>FE: subscription (pending_payment | pending_installation)
  FE->>API: POST /payments/payments/pay/ (phone)
  API->>D: STK Push
  D-->>U: M-Pesa PIN prompt
  D->>API: callback (token URL)
  API->>API: token/IP check · amount check
  API->>D: STK Query (independent verification)
  API->>API: mark completed · issue receipt (idempotent)
  alt installation complete / not required
    API->>N: provision PPPoE secret + profile, RADIUS user (job with rollback)
    API-->>U: SMS + in-app: active until …
  else awaiting installation
    API-->>U: payment held; activates when technician completes job
  end
  FE->>API: poll /payments/payments/{id}/status/ (and ws/me/)
```

### AI-proposed network change

AI tool `propose_config_change` → `ConfigChange(status=pending, proposed_by_ai=True)` → NOC engineer with
`network.approve` reviews diff → apply via RouterOS API (supported types) or "manual" instructions → rollback recorded →
auto-rollback on failure. AI has no tool that applies changes.

## Security controls (summary)

TLS everywhere via Caddy/HSTS; JWT rotation & blacklist; MFA; lockout; throttling (anon/user + stricter on OTP/portal);
RBAC + owner scoping on every endpoint; immutable audit; encrypted integration secrets; callback tokens + optional IP
allow-list + amount verification + STK Query; upload validation; CORS/CSRF allow-lists; security headers (frontend and
proxy); no secrets in repo (`.env.example` only); privacy requests (export/erasure) and retention policies (Kenya DPA 2019).
