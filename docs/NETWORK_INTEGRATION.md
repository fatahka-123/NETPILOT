# Network integration (MikroTik · FreeRADIUS · Starlink)

All network integrations run in **demo** mode until switched (`MIKROTIK_MODE`, `RADIUS_MODE`, `STARLINK_MODE`, or per
provider in Admin → Settings → Integrations). In demo mode the `DemoRouterClient` keeps state in cache and every value
it returns carries `simulated: true`, shown with a "Simulated" badge in the NOC.

> **Verification status:** the RouterOS and RADIUS code paths are written against the documented RouterOS API and the
> standard FreeRADIUS SQL schema and covered by tests in demo mode, but have **not yet been run against physical
> MikroTik routers or a live FreeRADIUS server**. Do the staging checklist at the end before going live.

## 1. MikroTik (RouterOS API over TLS)

Code: `backend/apps/network/mikrotik.py` (`RouterOSClient` via `librouteros`), `provisioning.py`, `monitoring.py`,
`diagnostics.py`, `changes.py`.

### Router preparation (RouterOS 7.x)
```routeros
# TLS API (8729) with a certificate
/certificate add name=api-ca common-name=api-ca key-usage=key-cert-sign,crl-sign
/certificate sign api-ca
/certificate add name=api common-name=<router-mgmt-ip>
/certificate sign api ca=api-ca
/ip service set api-ssl disabled=no certificate=api address=<netpilot-server-ip>/32
/ip service set api disabled=yes

# Least-privilege user for NetPilot
/user group add name=netpilot policy=read,write,api,!ftp,!ssh,!telnet,!winbox,!web,!sniff,!sensitive,!policy,!password
/user add name=netpilot group=netpilot password=<strong-secret> address=<netpilot-server-ip>/32

# Read-only user for the edge agent
/user group add name=netpilot-ro policy=read,api,!write,!ftp,!ssh,!telnet,!winbox,!web
/user add name=netpilot-agent group=netpilot-ro password=<secret>
```
Then add the router in NOC → Routers (host, port 8729, username, password — the password is Fernet-encrypted at rest)
and press **Test connection**. Set `MIKROTIK_MODE=live`.

### What NetPilot does on a router
| Action | RouterOS paths |
|---|---|
| Health polling (CPU, memory, uptime, version) | `/system/resource`, `/system/identity` |
| Interfaces & traffic | `/interface` |
| Active sessions | `/ppp/active`, `/ip/hotspot/active` |
| Package profiles (rate limits `up/down`) | `/ppp/profile`, `/ip/hotspot/user/profile` |
| Subscriber accounts | `/ppp/secret` (create/update/disable/remove), kick `/ppp/active` session on suspend |
| Hotspot vouchers | `/ip/hotspot/user` (with `limit-uptime`) |
| Diagnostics | `/ping`, `/ip/dhcp-server/lease` |
| Home/Business policies (parental control, device block) | firewall/address-list rules tagged per customer, replaced atomically (`replace_policy_rules`) — **only through approved config changes** |

### Provisioning jobs
`provision / suspend / restore / change_profile / deprovision` each create a `ProvisioningJob` with ordered steps
(router + RADIUS). A failed step triggers rollback of completed steps and an alert; jobs can be retried from NOC → Provisioning.
Service is **never** activated except from verified payment, a completed installation of a prepaid subscription, or an
audited manual activation by a user holding `finance.adjust`.

### Configuration changes
NOC → Changes: anyone with `network.configure` (or the AI) proposes; someone with `network.approve` approves; apply records
the previous state for rollback. Unsupported change types are marked **manual** with instructions instead of pretending to apply.

## 2. FreeRADIUS (SQL)

Code: `backend/apps/network/radius.py` writes `radcheck` (Cleartext-Password; `Auth-Type := Reject` when suspended),
`radreply` (`Mikrotik-Rate-Limit`, optional `Framed-IP-Address`), `radusergroup`, and reads `radacct` for usage.

- Database: separate `radius` DB (`infra/postgres/01-create-radius-db.sh` + `radius-schema.sql.tpl`), URL in `RADIUS_DATABASE_URL`.
- Server: `docker compose --profile network up -d freeradius` (config in `infra/freeradius/`).
- Router: download the ready script from NOC → Routers → a router → **Setup script**. It sets up the Starlink WAN and NAT,
  a WireGuard tunnel to the RADIUS server (RADIUS at 10.88.0.1; needed because Starlink addresses are shared and change),
  RADIUS for PPPoE and hotspot (`/ppp aaa set use-radius=yes accounting=yes interim-update=5m`, CoA on 3799) and a PPPoE
  server for home customers. See `infra/freeradius/README.md` for what each RADIUS attribute does.
- Set `RADIUS_MODE=live`. With RADIUS live, PPP secrets on the router are optional (RADIUS authenticates); NetPilot still
  sets profiles so local fallback matches.

## 3. Starlink

Starlink terminals have no cloud API for third parties, so NetPilot uses an **on-site edge agent** (`edge-agent/`) that reads
the dish's local gRPC API (`192.168.100.1:9200`) with the open-source `starlink-grpc-tools` and pushes real metrics
(state, latency, packet loss, throughput, obstruction, uptime, SNR) to `POST /api/v1/network/ingest/`
(`Authorization: Agent <token>`). Tokens are created in NOC → Agent tokens, stored hashed, optionally scoped to one node.
The agent also pushes per-PPPoE usage deltas from MikroTik counters. It never writes to devices.

Thresholds in alert rules raise alerts (e.g. latency > 120 ms, obstruction > 5 %, dish unreachable) that appear live in the NOC
and can open incidents with customer-impact lists and outage credits.

## Staging checklist before going live
1. One lab MikroTik + one test Starlink site, `MIKROTIK_MODE=live`, `RADIUS_MODE=live`, `STARLINK_MODE=agent`.
2. Router **Test connection** succeeds; NOC shows real CPU/interfaces without the Simulated badge.
3. Subscribe a test customer (M-Pesa sandbox), confirm PPP secret/RADIUS rows created and the CPE gets the right rate limit.
4. Let it expire → confirm suspension (Auth-Type Reject + session kicked); renew → restored.
5. Change package → profile change applied without reconnect issues.
6. Kill the router API mid-provision → job fails, rollback runs, alert raised.
7. Hotspot: buy via captive portal, voucher logs in through RADIUS, `limit-uptime` enforced.
8. Edge agent: metrics arrive, unplugging the dish raises an UNREACHABLE alert.
