# Module breakdown

Each platform from the specification maps to backend apps (API under `/api/v1/<app>/`) and frontend routes.

| # | Platform | Backend apps | Frontend | Highlights |
|---|---|---|---|---|
| 1 | **Admin Command Centre** | `analytics`, `accounts`, `core`, `customers`, `catalog`, `subscriptions`, `payments` | `/admin/*` | Executive dashboard (MRR, ARPU, churn, collections, network health), customers 360°, subscriptions, packages/bundles/promotions, employees/roles/shifts/performance, finance (invoices, refunds, reconciliation, cash flow), settings & integrations, audit log, reports |
| 2 | **Customer Portal** | `customers`, `subscriptions`, `payments`, `support`, `quality`, `notifications` | `/portal/*`, `/account` | Subscribe/renew/upgrade with proration, M-Pesa STK, receipts & statements, usage, speed test & diagnostics, tickets/live chat/AI help, installation tracking, profile/security/MFA/sessions/privacy |
| 3 | **Network Operations Centre** | `network` | `/noc/*` | Routers (live RouterOS stats, interfaces, PPP sessions, ping), Starlink terminals (agent metrics), topology map, alerts & rules, incidents (customer impact, outage credits), config changes with approval/rollback, provisioning jobs, inventory, subscriber sessions, reports; WebSocket live feed |
| 4 | **NetPilot Pay (M-Pesa)** | `payments` | `PaymentFlow`, `/portal/payments`, `/admin/finance` | STK Push, STK Query, C2B paybill/till with account matching, reversals/refunds with approval, invoices, receipts, promotional credit wallet, reconciliation against statements, manual payments (audited) |
| 5 | **AI Intelligence Centre** | `ai` | `/ai`, assistant widgets | Customer/network/business/technician/marketing/learning/career assistants with permission-scoped tools, RAG knowledge base (BM25), bandwidth forecasting (OLS), anomaly detection, explainable churn scores, growth areas, feedback themes, human approval for any network change |
| 6 | **Hotspot** | `hotspot` | `/wifi/[slug]`, `/admin/hotspots`, `/portal/hotspot` | Branded captive portal per location, phone OTP + consent, M-Pesa purchase → voucher, voucher login, daily free minutes, voucher batches/export, partner revenue share, MikroTik hotspot users + RADIUS |
| 7 | **NetPilot Home** | `home` | `/portal/home` | Wi-Fi networks & QR, connected devices, parental controls & schedules, guest Wi-Fi, device naming/blocking (policy applied via router change workflow) |
| 8 | **NetPilot Secure** | `secure` | `/portal/security` | DNS filtering profiles, threat events, CCTV/alarm services, security score & recommendations |
| 9 | **Academy** | `academy` | `/learn`, `/learn/courses/[slug]`, `/learn/teach`, `/verify/[code]` | Courses/lessons/quizzes/assignments, free/premium/subscription/sponsored access, M-Pesa enrolment, institutional licences, progress, PDF certificates with public verification, AI tutor, instructor applications, review workflow, earnings, discussions, live classes |
| 10 | **Market** | `market` | `/market`, `/market/[slug]`, `/market/orders`, `/market/vendor` | Vendor onboarding & verification, listings moderation, search/filter/compare, favourites, quotes, inquiries, orders with escrow-style release on delivery confirmation, disputes, reviews (verified purchase), ads, payouts, commissions |
| 11 | **Business** | `business` | `/business` | Multi-branch dashboard, SLA reports (PDF), employee device policies, guest networks, productivity services, service requests, account admins |
| 12 | **Community** | `community` | `/community` | Neighbourhood feed, classifieds (platform-relayed contact), events & registration, polls, local business directory & reviews, feedback, content flags & moderation, scam keyword/rate-limit screening, first-name-only privacy |
| 13 | **Rewards** | `rewards` | `/portal/rewards`, `/admin/rewards` | Points ledger, tiers, referral codes/QR with fraud checks, redemption catalogue (credit, data, partner offers), campaigns |
| 14 | **Careers** | `careers` | `/careers` | Seeker profiles, employer verification, job listings with fraud scoring, applications pipeline, saved jobs, alerts, freelance services & client inquiries, skills-gap analysis linked to Academy, AI career coach, reporting |
| 15 | **Entertainment** | `entertainment` | `/play` | Licensed partner catalogue (discovery & deep links only), watchlist, partner account links, promotional bundles, referral click analytics |
| 16 | **Cloud** | `cloud` | `/portal/cloud`, `/s/[token]` | Storage plans & quotas, folders, versioned files, secure share links (password/expiry/revocation), team members, backup jobs with client token & verification, access logs |
| 17 | **Quality** | `quality` | `/portal/internet`, `/status` | Browser speed tests against on-net servers, diagnostics reports attached to tickets, network health score, plain-language interpretation, public status page |
| 18 | **Coverage** | `coverage` | `/coverage`, `/admin/sales` | Coverage zones (public-safe checks), demand capture, leads pipeline, site surveys, expansion projects, inventory for builds, contact form |
| 19 | **Smart Living** | `smartliving` | `/portal/smart` | Devices (lights, plugs, sensors, cameras), commands, scenes, automations (schedules/triggers), energy & alerts — commands go through an integration adapter (demo by default) |
| 20 | **Support & Field Ops** | `support` | `/support-desk/*`, `/tech/*` | Tickets with SLA timers, auto-assignment, escalation, incident linking, internal notes, live chat, installations (coverage-aware estimator), work orders with checklists/photos/readings/sign-off/AI help, preventive maintenance, performance analytics |

## Cross-cutting (global) features

| Feature | Where |
|---|---|
| Notifications (in-app, SMS, WhatsApp, email, web push) with EN/SW templates & preferences | `notifications` |
| Global search (customers, subscriptions, tickets, routers, payments, listings…) | `core/search.py`, AppShell |
| KES formatting, Kenyan phone normalisation (2547…), Africa/Nairobi timezone | `accounts/validators.py`, `lib/format.ts` |
| Reporting & export (CSV/PDF) | `core/reports.py` |
| Audit trail | `core/audit.py`, `/admin/audit` |
| Privacy (consent, export/erasure requests, retention) | `core/privacy.py`, `/account`, `/admin/settings` |
| Product engine (products, packages, bundles, promotions, quotes, recommendations) | `catalog` |
| Integration layer (modes, encrypted secrets, logs, test connection) | `core/integrations.py` |
| Public websites: corporate, packages, partner/reseller, help centre | `frontend/src/app/(public)` |
