# Phased plan

The code for all phases exists in this repository. The phases describe the order in which to **switch things on in
production**, each gated by real-world verification, so the business can start earning on the core ISP before the
ecosystem launches.

| Phase | Scope | Go-live gate |
|---|---|---|
| **0 — Foundation** | Infrastructure (Docker, Postgres, Redis, Caddy/HTTPS, backups), auth/RBAC/MFA, audit, settings, integration layer, public websites | Staging deployed on the real domain; `check --deploy` clean; daily DB backup restore-tested; owner + staff accounts with MFA |
| **1 — Core ISP** | Customers, packages, subscriptions, M-Pesa (STK + C2B), MikroTik + FreeRADIUS provisioning, customer portal, notifications (SMS), basic NOC | Network & payment staging checklists pass ([NETWORK](NETWORK_INTEGRATION.md#staging-checklist-before-going-live), [PAYMENT](PAYMENT_INTEGRATION.md#going-to-sandbox--live)); 10 friendly-customer pilot for 2 weeks with zero unpaid activations |
| **2 — Operations** | Support desk & SLAs, installations, technician app, work orders, maintenance, incidents & outage credits, Starlink edge agent, alerting, Prometheus/Grafana, reconciliation | Every pilot site reporting real Starlink metrics; on-call rota; first monthly reconciliation balanced |
| **3 — Growth** | Hotspot (captive portal + vouchers), partners/resellers & commissions, rewards & referrals, coverage/demand & sales pipeline, business accounts & SLA reports | Hotspot pilot venue live; partner agreement & commission policy signed; referral fraud rules reviewed |
| **4 — Intelligence** | AI assistants (switch `AI_MODE=live`), knowledge base curation, forecasting, anomaly detection, churn | Knowledge base reviewed; assistant answers spot-checked; Data Protection Impact Assessment for AI processing |
| **5 — Home & Secure** | NetPilot Home (device/parental controls), Secure (DNS filtering, CCTV), Smart Living, Cloud | Device-integration partners chosen; policy changes tested through approval workflow; storage backend & backups sized |
| **6 — Ecosystem** | Academy, Market, Community, Careers, Entertainment | Content/licensing agreements, vendor & employer verification procedures, moderation staffing, marketplace terms reviewed by a lawyer |

## Ongoing after launch
- Full Kiswahili translation of the web interface (text extraction + `sw` dictionary).
- Native mobile apps (the PWA covers mobile today).
- Load testing at target scale (k6/Locust) and Postgres tuning/read replicas.
- External penetration test before Phase 3.
