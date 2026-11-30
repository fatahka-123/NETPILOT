# FreeRADIUS

The compose file runs `freeradius/freeradius-server` with the SQL module pointed at the `radius` database.
NetPilot provisions PPPoE and hotspot users into `radcheck`/`radreply`/`radusergroup` (see `backend/apps/network/radius.py`).

To enable SQL authorisation/accounting in the default site, ensure `sql` is listed in the `authorize`, `accounting`,
`session` and `post-auth` sections of `sites-enabled/default` (it is in the stock image, commented with `-sql`; the leading
dash means "use if present", so mounting `mods-enabled/sql` is enough).

MikroTik side: `/radius add service=ppp,hotspot address=<radius-ip> secret=<RADIUS_NAS_SECRET>` and
`/ppp aaa set use-radius=yes accounting=yes interim-update=5m`. See `docs/NETWORK_INTEGRATION.md`.
