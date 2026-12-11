#!/bin/bash
# NetPilot RADIUS server installer — for a fresh Ubuntu 22.04 / 24.04 server (e.g. a DigitalOcean droplet).
#
#   curl -fsSL https://YOUR-NETPILOT/api/v1/network/radius-server/install.sh | sudo bash -s -- https://YOUR-NETPILOT CODE
#
# Installs FreeRADIUS + PostgreSQL + WireGuard, makes every password here on the server, registers with NetPilot
# using the one-time CODE (from NetPilot → Devices → RADIUS server), then keeps the routers' tunnel keys in sync
# every minute. Safe to run again: it keeps the passwords it already made.
#
# Options (set before "sudo bash"):  PUBLIC_RADIUS=yes  also answer RADIUS from any internet address (for Omada /
# Ruijie sites without a NetPilot MikroTik). Off by default: only routers inside the private tunnel are answered.
set -euo pipefail

NETPILOT_URL="${1:-}"; CODE="${2:-}"
PUBLIC_RADIUS="${PUBLIC_RADIUS:-no}"
TEST_MODE="${NETPILOT_RADIUS_TEST_MODE:-0}"     # used by NetPilot's own tests: no apt, firewall, tunnel or systemd
VERSION="1.1"
CONF=/etc/netpilot-radius
RADDB=/etc/freeradius/3.0

say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "Run with sudo."
[ -n "$NETPILOT_URL" ] && [ -n "$CODE" ] || die "Usage: ... | sudo bash -s -- https://YOUR-NETPILOT SETUP-CODE"
NETPILOT_URL="${NETPILOT_URL%/}"

if [ "$TEST_MODE" != 1 ]; then
  say "Installing FreeRADIUS, PostgreSQL and WireGuard (takes 2-4 minutes)"
  export DEBIAN_FRONTEND=noninteractive
  # A fresh server often runs its own updates on first boot: wait for them instead of failing.
  command -v cloud-init >/dev/null && cloud-init status --wait >/dev/null 2>&1 || true
  APT="apt-get -o DPkg::Lock::Timeout=900"
  $APT update -q
  $APT install -y -q freeradius freeradius-postgresql freeradius-utils postgresql wireguard-tools ufw curl jq openssl ca-certificates
fi
for c in freeradius psql wg jq curl openssl; do command -v "$c" >/dev/null || die "$c is missing"; done

say "Making this server's passwords (kept in $CONF, readable by root only)"
mkdir -p "$CONF"; chmod 700 "$CONF"
rnd() { openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
if [ ! -f "$CONF/secrets.env" ]; then
  umask 077
  { echo "DB_RADIUS_PW=$(rnd 32)"; echo "DB_NETPILOT_PW=$(rnd 40)"; echo "NAS_SECRET=$(rnd 40)"; } > "$CONF/secrets.env"
fi
# shellcheck disable=SC1091
. "$CONF/secrets.env"
if [ ! -f "$CONF/wg.key" ]; then umask 077; wg genkey > "$CONF/wg.key"; fi
WG_PUB="$(wg pubkey < "$CONF/wg.key")"

PUBLIC_IP="${PUBLIC_IP:-}"
[ -n "$PUBLIC_IP" ] || PUBLIC_IP="$(curl -fsS --max-time 3 http://169.254.169.254/metadata/v1/interfaces/public/0/ipv4/address 2>/dev/null || true)"
[ -n "$PUBLIC_IP" ] || PUBLIC_IP="$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || true)"
[ -n "$PUBLIC_IP" ] || PUBLIC_IP="$(hostname -I | awk '{print $1}')"

say "Setting up the RADIUS database"
PGV="$(ls /etc/postgresql | sort -V | tail -1)"
PGCONF="/etc/postgresql/$PGV/main"
psql_root() { if [ -n "${TEST_PG_ADMIN_URL:-}" ]; then psql "$TEST_PG_ADMIN_URL" -v ON_ERROR_STOP=1 "$@"; else sudo -u postgres psql -v ON_ERROR_STOP=1 "$@"; fi; }
psql_root -q <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='radius') THEN CREATE ROLE radius LOGIN; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='netpilot_writer') THEN CREATE ROLE netpilot_writer LOGIN; END IF;
END \$\$;
ALTER ROLE radius PASSWORD '${DB_RADIUS_PW}';
ALTER ROLE netpilot_writer PASSWORD '${DB_NETPILOT_PW}';
SQL
psql_root -tAc "SELECT 1 FROM pg_database WHERE datname='radius'" | grep -q 1 || psql_root -q -c "CREATE DATABASE radius OWNER radius"
psql_root -q -d radius <<'SQL'
CREATE TABLE IF NOT EXISTS radacct (
  RadAcctId bigserial PRIMARY KEY, AcctSessionId text NOT NULL, AcctUniqueId text NOT NULL UNIQUE, UserName text, Realm text,
  NASIPAddress inet NOT NULL, NASPortId text, NASPortType text, AcctStartTime timestamp with time zone, AcctUpdateTime timestamp with time zone,
  AcctStopTime timestamp with time zone, AcctInterval bigint, AcctSessionTime bigint, AcctAuthentic text, ConnectInfo_start text,
  ConnectInfo_stop text, AcctInputOctets bigint, AcctOutputOctets bigint, CalledStationId text, CallingStationId text,
  AcctTerminateCause text, ServiceType text, FramedProtocol text, FramedIPAddress inet, FramedIPv6Address inet, FramedIPv6Prefix inet,
  FramedInterfaceId text, DelegatedIPv6Prefix inet, Class text);
CREATE INDEX IF NOT EXISTS radacct_active_session_idx ON radacct (AcctUniqueId) WHERE AcctStopTime IS NULL;
CREATE INDEX IF NOT EXISTS radacct_start_user_idx ON radacct (AcctStartTime, UserName);
CREATE TABLE IF NOT EXISTS radcheck (id serial PRIMARY KEY, UserName text NOT NULL DEFAULT '', Attribute text NOT NULL DEFAULT '', op varchar(2) NOT NULL DEFAULT '==', Value text NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS radcheck_UserName ON radcheck (UserName, Attribute);
CREATE TABLE IF NOT EXISTS radgroupcheck (id serial PRIMARY KEY, GroupName text NOT NULL DEFAULT '', Attribute text NOT NULL DEFAULT '', op varchar(2) NOT NULL DEFAULT '==', Value text NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS radgroupcheck_GroupName ON radgroupcheck (GroupName, Attribute);
CREATE TABLE IF NOT EXISTS radgroupreply (id serial PRIMARY KEY, GroupName text NOT NULL DEFAULT '', Attribute text NOT NULL DEFAULT '', op varchar(2) NOT NULL DEFAULT '=', Value text NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS radgroupreply_GroupName ON radgroupreply (GroupName, Attribute);
CREATE TABLE IF NOT EXISTS radreply (id serial PRIMARY KEY, UserName text NOT NULL DEFAULT '', Attribute text NOT NULL DEFAULT '', op varchar(2) NOT NULL DEFAULT '=', Value text NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS radreply_UserName ON radreply (UserName, Attribute);
CREATE TABLE IF NOT EXISTS radusergroup (id serial PRIMARY KEY, UserName text NOT NULL DEFAULT '', GroupName text NOT NULL DEFAULT '', priority integer NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS radusergroup_UserName ON radusergroup (UserName);
CREATE TABLE IF NOT EXISTS radpostauth (id bigserial PRIMARY KEY, username text NOT NULL, pass text, reply text, CalledStationId text, CallingStationId text, authdate timestamp with time zone NOT NULL default now(), Class text);
CREATE TABLE IF NOT EXISTS nasreload (NASIPAddress inet PRIMARY KEY, ReloadTime timestamp with time zone NOT NULL);  -- FreeRADIUS 3.2 session counting
CREATE TABLE IF NOT EXISTS nas (id serial PRIMARY KEY, nasname text NOT NULL, shortname text NOT NULL, type text NOT NULL DEFAULT 'other', ports integer, secret text NOT NULL, server text, community text, description text);
-- FreeRADIUS (local): everything. NetPilot (remote): only the logins it manages, and read-only usage.
GRANT ALL ON ALL TABLES IN SCHEMA public TO radius;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO radius;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM netpilot_writer;
GRANT SELECT, INSERT, UPDATE, DELETE ON radcheck, radreply, radusergroup, radgroupcheck, radgroupreply TO netpilot_writer;
GRANT SELECT ON radacct, radpostauth TO netpilot_writer;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO netpilot_writer;
SQL

if [ "$TEST_MODE" != 1 ]; then
  say "Letting NetPilot reach the database (encrypted connections and its own password only)"
  sed -i "s/^#\?listen_addresses.*/listen_addresses = '*'/" "$PGCONF/postgresql.conf"
  grep -q "^ssl = on" "$PGCONF/postgresql.conf" || echo "ssl = on" >> "$PGCONF/postgresql.conf"
  grep -q "netpilot_writer" "$PGCONF/pg_hba.conf" || cat >> "$PGCONF/pg_hba.conf" <<'HBA'
# NetPilot (managed by netpilot-radius installer): encrypted, password, this database and user only
hostssl radius netpilot_writer 0.0.0.0/0 scram-sha-256
hostssl radius netpilot_writer ::/0      scram-sha-256
HBA
  systemctl restart postgresql
fi
DB_HOST="${PUBLIC_IP}"
DATABASE_URL="postgres://netpilot_writer:${DB_NETPILOT_PW}@${DB_HOST}:5432/radius?sslmode=require"

say "Configuring FreeRADIUS"
FR_DB_HOST="${FR_DB_HOST:-localhost}"; FR_DB_PORT="${FR_DB_PORT:-5432}"
umask 027
cat > "$RADDB/mods-available/sql" <<EOF
# Written by the NetPilot RADIUS installer.
sql {
	dialect = "postgresql"
	driver = "rlm_sql_postgresql"
	server = "${FR_DB_HOST}"
	port = ${FR_DB_PORT}
	login = "radius"
	password = "${DB_RADIUS_PW}"
	radius_db = "radius"
	acct_table1 = "radacct"
	acct_table2 = "radacct"
	postauth_table = "radpostauth"
	authcheck_table = "radcheck"
	groupcheck_table = "radgroupcheck"
	authreply_table = "radreply"
	groupreply_table = "radgroupreply"
	usergroup_table = "radusergroup"
	read_groups = yes
	read_profiles = yes
	delete_stale_sessions = yes
	read_clients = no
	client_table = "nas"
	pool {
		start = 2
		min = 2
		max = 16
		spare = 4
		uses = 0
		retry_delay = 30
		lifetime = 0
		idle_timeout = 60
	}
	group_attribute = "SQL-Group"
	\$INCLUDE \${modconfdir}/\${.:name}/main/\${dialect}/queries.conf
}
EOF
ln -sf ../mods-available/sql "$RADDB/mods-enabled/sql"
rm -f "$RADDB/mods-enabled/eap" "$RADDB/sites-enabled/default" "$RADDB/sites-enabled/inner-tunnel"

cat > "$RADDB/sites-available/netpilot" <<'EOF'
# NetPilot RADIUS site (written by the installer): MikroTik / Omada / Ruijie hotspot and PPPoE logins.
server netpilot {
	listen {
		type = auth
		ipaddr = *
		port = 1812
		limit {
			max_connections = 0
			lifetime = 0
			idle_timeout = 30
		}
	}
	listen {
		type = acct
		ipaddr = *
		port = 1813
	}
	authorize {
		filter_username
		preprocess
		chap
		mschap
		sql
		if (notfound) {
			reject
		}
		expiration
		logintime
		pap
	}
	authenticate {
		Auth-Type PAP {
			pap
		}
		Auth-Type CHAP {
			chap
		}
		Auth-Type MS-CHAP {
			mschap
		}
	}
	preacct {
		preprocess
		acct_unique
	}
	accounting {
		sql
		attr_filter.accounting_response
	}
	session {
		sql
	}
	post-auth {
		update request {
			&User-Password !* ANY
			&CHAP-Password !* ANY
		}
		sql
		Post-Auth-Type REJECT {
			update request {
				&User-Password !* ANY
				&CHAP-Password !* ANY
			}
			sql
			attr_filter.access_reject
		}
	}
}
EOF
ln -sf ../sites-available/netpilot "$RADDB/sites-enabled/netpilot"

{
  echo "# Written by the NetPilot RADIUS installer. Routers come through the private tunnel (10.88.0.0/24)."
  echo "client netpilot-routers {"; echo "	ipaddr = 10.88.0.0/24"; echo "	secret = \"${NAS_SECRET}\""; echo "	nas_type = other"; echo "}"
  echo "client localhost {"; echo "	ipaddr = 127.0.0.1"; echo "	secret = \"${NAS_SECRET}\""; echo "	nas_type = other"; echo "}"
  if [ "$PUBLIC_RADIUS" = yes ]; then
    echo "# PUBLIC_RADIUS=yes: also accept Omada / Ruijie sites from any address (shared secret required)."
    echo "client public-sites {"; echo "	ipaddr = 0.0.0.0/0"; echo "	secret = \"${NAS_SECRET}\""; echo "	nas_type = other"; echo "}"
  fi
} > "$RADDB/clients.conf"
chgrp freerad "$RADDB/mods-available/sql" "$RADDB/clients.conf" "$RADDB/sites-available/netpilot" 2>/dev/null || true
chmod 640 "$RADDB/mods-available/sql" "$RADDB/clients.conf"
freeradius -C >/dev/null 2>"$CONF/check.log" || { cat "$CONF/check.log"; die "FreeRADIUS settings check failed (details above)."; }

if [ "$TEST_MODE" != 1 ]; then
  say "Starting the private router tunnel (WireGuard 10.88.0.1, UDP 51820)"
  umask 077
  cat > "$CONF/wg0.base" <<EOF
[Interface]
Address = 10.88.0.1/24
ListenPort = 51820
PrivateKey = $(cat "$CONF/wg.key")
EOF
  [ -f /etc/wireguard/wg0.conf ] || cp "$CONF/wg0.base" /etc/wireguard/wg0.conf
  systemctl enable --now wg-quick@wg0
  systemctl enable freeradius
  systemctl restart freeradius

  say "Firewall: SSH, the tunnel, the database for NetPilot, RADIUS from the tunnel"
  ufw allow OpenSSH >/dev/null
  ufw allow 51820/udp >/dev/null
  ufw allow 5432/tcp >/dev/null
  ufw allow in on wg0 to any port 1812:1813 proto udp >/dev/null
  [ "$PUBLIC_RADIUS" = yes ] && ufw allow 1812:1813/udp >/dev/null
  ufw --force enable >/dev/null
fi

say "Registering with NetPilot"
PUB_FLAG=false; [ "$PUBLIC_RADIUS" = yes ] && PUB_FLAG=true
BODY="$(jq -n --arg code "$CODE" --arg db "$DATABASE_URL" --arg sec "$NAS_SECRET" --arg ip "$PUBLIC_IP" --arg key "$WG_PUB" \
  --arg v "$VERSION" --argjson pub "$PUB_FLAG" '{code:$code, database_url:$db, nas_secret:$sec, public_ip:$ip, wg_public_key:$key, public_radius:$pub, version:$v}')"
RESP="$(curl -sS --max-time 30 -X POST -H 'Content-Type: application/json' --data "$BODY" "$NETPILOT_URL/api/v1/network/radius-server/enroll/")" || die "Couldn't reach NetPilot at $NETPILOT_URL"
TOKEN="$(echo "$RESP" | jq -r '.token // empty')"
[ -n "$TOKEN" ] || die "NetPilot refused the registration: $(echo "$RESP" | jq -r '.detail // .' 2>/dev/null)"
umask 077
{ echo "NETPILOT_URL=$NETPILOT_URL"; echo "TOKEN=$TOKEN"; } > "$CONF/netpilot.env"

say "Installing the every-minute sync (router tunnel keys + health report)"
cat > /usr/local/sbin/netpilot-radius-sync <<'EOF'
#!/bin/bash
# Asks NetPilot for the routers' tunnel keys and reports this server's health. Runs every minute.
set -euo pipefail
. /etc/netpilot-radius/netpilot.env
act() { systemctl is-active --quiet "$1" && echo true || echo false; }
UP=0
if command -v wg >/dev/null && wg show wg0 >/dev/null 2>&1; then
  NOW=$(date +%s); for t in $(wg show wg0 latest-handshakes | awk '{print $2}'); do [ $((NOW - t)) -lt 180 ] && UP=$((UP + 1)); done
fi
HEALTH="$(jq -n --argjson fr "$(act freeradius)" --argjson pg "$(act postgresql)" --argjson wg "$(act wg-quick@wg0)" --argjson up "$UP" \
  --argjson disk "$(df -m / | awk 'NR==2{print $4}')" --arg load "$(cut -d' ' -f1 /proc/loadavg)" \
  '{freeradius:$fr, postgres:$pg, wireguard:$wg, peers_up:$up, disk_free_mb:$disk, load:$load}')"
RESP="$(curl -fsS --max-time 20 -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' --data "$HEALTH" "$NETPILOT_URL/api/v1/network/radius-server/sync/")"
[ -f /etc/netpilot-radius/wg0.base ] || exit 0
TMP="$(mktemp)"; chmod 600 "$TMP"
cat /etc/netpilot-radius/wg0.base > "$TMP"
echo "$RESP" | jq -r '.peers[] | "\n[Peer]\n# \(.name)\nPublicKey = \(.public_key)\nAllowedIPs = \(.address)/32\n"' >> "$TMP"
if ! cmp -s "$TMP" /etc/wireguard/wg0.conf; then
  install -m 600 "$TMP" /etc/wireguard/wg0.conf
  wg syncconf wg0 <(wg-quick strip wg0)
fi
rm -f "$TMP"
EOF
chmod 700 /usr/local/sbin/netpilot-radius-sync
if [ "$TEST_MODE" != 1 ]; then
  cat > /etc/systemd/system/netpilot-radius-sync.service <<'EOF'
[Unit]
Description=NetPilot RADIUS sync (router keys + health)
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/netpilot-radius-sync
EOF
  cat > /etc/systemd/system/netpilot-radius-sync.timer <<'EOF'
[Unit]
Description=Run NetPilot RADIUS sync every minute
[Timer]
OnBootSec=30s
OnUnitActiveSec=60s
[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now netpilot-radius-sync.timer
  /usr/local/sbin/netpilot-radius-sync || true
fi

say "Installing housekeeping (every 5 minutes: close dead sessions, keep the database small)"
cat > /usr/local/sbin/netpilot-radius-housekeeping <<'HK'
#!/bin/bash
# A router that loses power never says "session ended". Each Wi-Fi code / PPPoE login may only be used once at a time,
# so that customer would stay locked out. Close sessions that have gone quiet:
#  - MikroTik routers in the tunnel send an update every 5 minutes: quiet for 20 minutes = gone.
#  - Other devices (Omada / Ruijie) may not send updates: close after 24 hours.
# Then drop old history: sessions after 13 months, login attempts after 90 days.
set -euo pipefail
cd /
sudo -u postgres psql -q -d radius -v ON_ERROR_STOP=1 <<'SQL'
UPDATE radacct SET acctstoptime = now(), acctterminatecause = 'Stale-Session'
 WHERE acctstoptime IS NULL
   AND ((nasipaddress << '10.88.0.0/24' AND COALESCE(acctupdatetime, acctstarttime) < now() - interval '20 minutes')
     OR (COALESCE(acctupdatetime, acctstarttime) < now() - interval '24 hours'));
DELETE FROM radacct WHERE acctstoptime < now() - interval '13 months';
DELETE FROM radpostauth WHERE authdate < now() - interval '90 days';
SQL
HK
chmod 700 /usr/local/sbin/netpilot-radius-housekeeping
if [ "$TEST_MODE" != 1 ]; then
  cat > /etc/systemd/system/netpilot-radius-housekeeping.service <<'HK'
[Unit]
Description=NetPilot RADIUS housekeeping (dead sessions, old history)
After=postgresql.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/netpilot-radius-housekeeping
HK
  cat > /etc/systemd/system/netpilot-radius-housekeeping.timer <<'HK'
[Unit]
Description=Run NetPilot RADIUS housekeeping every 5 minutes
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
HK
  systemctl daemon-reload
  systemctl enable --now netpilot-radius-housekeeping.timer
fi

say "Done. This RADIUS server is registered with NetPilot."
echo "  Public address:   $PUBLIC_IP"
echo "  Tunnel address:   10.88.0.1  (WireGuard UDP 51820)"
echo "  Next, in NetPilot → Devices → RADIUS server: press Test, then Go live."
echo "  (Passwords stay on this server in $CONF and in NetPilot, encrypted. Nothing to copy.)"
