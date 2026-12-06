# FreeRADIUS for NetPilot

Tested end to end against NetPilot (`backend/tests/test_radius_server.py`, run with `NETPILOT_RADIUS_TEST=1`).

Files:
- `mods-enabled/sql` — PostgreSQL module; connection from environment (`RADIUS_DB_HOST`, `RADIUS_DB_PORT`,
  `RADIUS_DB_USER`, `RADIUS_DB_PASSWORD`, `RADIUS_DB_NAME`). No password in the file.
- `sites-enabled/netpilot` — the only site: authorize (sql + expiration), session (Simultaneous-Use from radacct),
  accounting (start/interim/stop into radacct), post-auth log **without passwords**.
- `clients.conf` — routers are accepted only from the WireGuard tunnel network `10.88.0.0/24` with `RADIUS_NAS_SECRET`
  (Starlink sites share and change public addresses, so addresses can't identify a router).

What NetPilot writes per login (`backend/apps/network/radius.py`):
- `radcheck`: `Cleartext-Password`; `Auth-Type := Reject` when blocked; `Simultaneous-Use` (device limit);
  `NAS-Identifier ==` (Wi-Fi codes only work at the venue they were bought for); `Expiration` (paid-until time:
  RADIUS refuses the login after it and shortens Session-Timeout, even if NetPilot can't be reached).
- `radreply`: `Mikrotik-Rate-Limit`, data cap (`Mikrotik-Total-Limit[-Gigawords]`), `Session-Timeout`, static IP.

Router side: NOC → Routers → a router → **Setup script** (Starlink WAN + NAT, WireGuard tunnel to 10.88.0.1, RADIUS for
PPPoE and hotspot with 5-minute accounting, PPPoE server). Hotspot venues: Public hotspot → Locations → Router script.
