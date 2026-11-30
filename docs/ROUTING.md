# Routing

## Public origin (via Caddy)

| Path prefix | Served by |
|---|---|
| `/api/*`, `/ws/*`, `/media/*`, `/static/*`, `/django-admin/*`, `/health/` | Django (uvicorn ASGI) |
| `/metrics/` | blocked publicly (404); scraped internally by Prometheus |
| everything else | Next.js |

In development Next.js (`:3000`) rewrites `/api` and `/media` to Django (`:8000`); WebSockets connect to `:8000` directly.

## Frontend routes

Landing page after login is chosen by role (`homeFor` in `src/lib/auth.tsx`): customers → `/portal`, business customers → `/business`, network admins → `/noc`, support agents → `/support-desk`, field technicians → `/tech`, sales agents → `/admin/sales`, business partners → `/partner-portal`, vendors → `/market/vendor`, instructors → `/learn/teach`, owner/super admin/operations/finance → `/admin`.

### Public websites (no login) — `src/app/(public)`
| Route | Purpose |
|---|---|
| `/` | Corporate home |
| `/about`, `/contact`, `/blog`, `/privacy`, `/status` | Corporate pages, contact form, public network status |
| `/residential`, `/business-internet`, `/smart-home`, `/packages`, `/coverage` | Packages website (package recommender, coverage checker map) |
| `/partners`, `/join` | Partner/reseller website & applications; customer sign-up (referral/partner codes) |
| `/help`, `/help/[slug]`, `/faq` | Help centre (knowledge base search + AI) |
| `/verify/[code]` | Academy certificate verification |
| `/s/[token]` | NetPilot Cloud shared-file download |
| `/wifi/[slug]` | Hotspot captive portal (MikroTik redirects here) |
| `/login`, `/forgot-password` | Authentication |

### Signed-in portals
| Prefix | Who | Pages |
|---|---|---|
| `/account` | everyone | profile, security (password, MFA, sessions, login history), notification preferences, privacy requests |
| `/portal` | customers | dashboard, `subscribe`, `subscription`, `internet` (speed test/diagnostics), `payments`, `support`, `installation`, `home`, `rewards`, `security`, `smart`, `cloud`, `hotspot` |
| `/business` | business/institutional customers | overview & SLA, branches, employee access, guest Wi-Fi, services, admins |
| `/admin` | management/admin staff | executive dashboard, `customers` (+`[id]`), `subscriptions`, `packages`, `employees`, `finance`, `sales`, `hotspots`, `rewards`, `partners`, `business`, `ecosystem`, `reports`, `settings`, `audit` |
| `/noc` | NOC | overview, `routers` (+`[id]`), `starlink`, `topology`, `alerts`, `incidents`, `changes`, `provisioning`, `inventory`, `subscribers`, `reports` |
| `/support-desk` | support agents/supervisors | ticket queue, `chats`, `installations`, `work-orders`, `maintenance`, `analytics` |
| `/tech` | technicians | my jobs, `[id]` job detail (checklist, photos, readings, completion, AI help) |
| `/ai` | staff with `ai.use_staff` | assistants, forecasts, anomalies, churn & growth, knowledge base |
| `/partner-portal` | partners | overview, refer customers, commissions, payouts, hotspots, training |
| `/learn` | everyone | catalogue, my learning, `courses/[slug]`, `teach` |
| `/market` | everyone | browse, `[slug]`, `orders`, `vendor` |
| `/community`, `/careers`, `/play` | everyone | Community, Careers, Entertainment |

## API routes

See [API.md](API.md). Every backend app is mounted at `/api/v1/<app>/`; the root also exposes `/health/`, `/metrics/`, `/api/schema/`, `/api/docs/`, `/api/redoc/` and `/django-admin/`.
