"""
FreeRADIUS integration (SQL module).

NetPilot writes subscriber credentials and policy into the standard FreeRADIUS
schema (radcheck, radreply, radusergroup, radgroupreply) in a separate database
configured by RADIUS_DATABASE_URL. MikroTik routers authenticate PPPoE/hotspot
users against FreeRADIUS and receive Mikrotik-Rate-Limit from radreply.

Suspension uses Auth-Type := Reject so the account is retained but cannot log in;
an active session is then disconnected via the router API (or CoA/Disconnect).

In demo mode the local RadiusAccount table is the only store and is marked "demo".
"""
from django.conf import settings
from django.utils import timezone

from apps.core.exceptions import IntegrationError
from apps.core.integrations import integration_mode, logged_call

from .models import RadiusAccount


def _connect():
    from .radius_server import database_url

    url = database_url()
    if not url:
        raise IntegrationError("No RADIUS server is connected (NetPilot → RADIUS server)", kind="freeradius", retryable=False)
    import psycopg

    return psycopg.connect(url, connect_timeout=5)


def _write_sql(username, password, group, reply_attrs, enabled, check_attrs=()):
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM radcheck WHERE username=%s", (username,))
        cur.execute("DELETE FROM radreply WHERE username=%s", (username,))
        cur.execute("DELETE FROM radusergroup WHERE username=%s", (username,))
        cur.execute("INSERT INTO radcheck (username, attribute, op, value) VALUES (%s,'Cleartext-Password',':=',%s)",
                    (username, password))
        if not enabled:
            cur.execute("INSERT INTO radcheck (username, attribute, op, value) VALUES (%s,'Auth-Type',':=','Reject')", (username,))
        for attr, op, value in check_attrs:
            cur.execute("INSERT INTO radcheck (username, attribute, op, value) VALUES (%s,%s,%s,%s)", (username, attr, op, str(value)))
        for attr, value in reply_attrs.items():
            cur.execute("INSERT INTO radreply (username, attribute, op, value) VALUES (%s,%s,':=',%s)", (username, attr, str(value)))
        cur.execute("INSERT INTO radusergroup (username, groupname, priority) VALUES (%s,%s,1)", (username, group))
        conn.commit()


def _set_enabled_sql(username, enabled):
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM radcheck WHERE username=%s AND attribute='Auth-Type'", (username,))
        if not enabled:
            cur.execute("INSERT INTO radcheck (username, attribute, op, value) VALUES (%s,'Auth-Type',':=','Reject')", (username,))
        conn.commit()


def logins():
    """Every login in the RADIUS database → whether it's allowed in (no Reject). Used to spot logins added by hand."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT username, bool_or(attribute='Auth-Type' AND value='Reject') FROM radcheck GROUP BY username")
        return {name: not rejected for name, rejected in cur.fetchall()}


def _delete_sql(username):
    with _connect() as conn, conn.cursor() as cur:
        for table in ("radcheck", "radreply", "radusergroup"):
            cur.execute(f"DELETE FROM {table} WHERE username=%s", (username,))  # noqa: S608 (fixed table names)
        conn.commit()


def upsert_user(username, password, group, rate_limit, *, enabled=True, service="pppoe", static_ip=None,
                session_timeout=None, total_bytes=None, simultaneous_use=None, nas_identifier="", access_until=None,
                address_list=None, pool=None):
    """Writes a login to FreeRADIUS.

    simultaneous_use: how many devices may be signed in at once (checked by FreeRADIUS against open sessions).
    nas_identifier: only this router may log the user in, so a code bought at one venue can't be used at another
    venue that shares the same RADIUS server.
    access_until: the moment paid access ends. RADIUS itself refuses the login after it and the router ends a live
    session then (Session-Timeout), so nobody stays online past their plan even if NetPilot can't be reached."""
    mode = integration_mode("freeradius")
    if simultaneous_use is None and service == "pppoe":
        simultaneous_use = 1  # one home connection per account: stops an account being shared from several places
    checks = []
    if simultaneous_use:
        checks.append(("Simultaneous-Use", ":=", int(simultaneous_use)))
    if nas_identifier:
        checks.append(("NAS-Identifier", "==", nas_identifier))
    if access_until is not None:
        # FreeRADIUS's expiration module refuses logins after this and shortens Session-Timeout to the time left.
        if access_until <= timezone.now():
            enabled = False
        checks.append(("Expiration", ":=", int(access_until.timestamp())))
    attrs = {"Mikrotik-Rate-Limit": rate_limit}
    if total_bytes:
        # MikroTik data cap: low 32 bits + "gigawords" (multiples of 4 GiB) for bigger bundles.
        attrs["Mikrotik-Total-Limit"] = int(total_bytes) % (2 ** 32)
        attrs["Mikrotik-Total-Limit-Gigawords"] = int(total_bytes) // (2 ** 32)
    if static_ip:
        attrs["Framed-IP-Address"] = static_ip
    elif pool:
        attrs["Framed-Pool"] = pool  # the plan's Active IP Pool on the router
    if address_list:
        attrs["Mikrotik-Address-List"] = address_list
    if session_timeout:
        attrs["Session-Timeout"] = int(session_timeout)
    with logged_call("freeradius", "upsert_user", mode=mode, request_summary={"username": username, "group": group}) as rec:
        if mode in ("live", "sandbox"):
            _write_sql(username, password, group, attrs, enabled, checks)
            status = "synced"
        elif mode == "demo":
            status = "demo"
        else:
            raise IntegrationError("RADIUS integration disabled", kind="freeradius", retryable=False)
        acct, _ = RadiusAccount.objects.update_or_create(
            username=username,
            defaults={"group": group, "attributes": {**attrs, **{f"check:{a}": v for a, _, v in checks}}, "is_enabled": enabled, "service": service,
                      "sync_status": status, "last_synced_at": timezone.now()})
        rec["response"] = {"status": status}
        return acct


def set_enabled(username, enabled):
    mode = integration_mode("freeradius")
    with logged_call("freeradius", "set_enabled", mode=mode, request_summary={"username": username, "enabled": enabled}):
        if mode in ("live", "sandbox"):
            _set_enabled_sql(username, enabled)
        RadiusAccount.objects.filter(username=username).update(is_enabled=enabled, last_synced_at=timezone.now())


def delete_user(username):
    mode = integration_mode("freeradius")
    with logged_call("freeradius", "delete_user", mode=mode, request_summary={"username": username}):
        if mode in ("live", "sandbox"):
            _delete_sql(username)
        RadiusAccount.objects.filter(username=username).delete()


def accounting_usage(username, since, mac=""):
    """Reads radacct for usage (bytes) since a timestamp, for one device when mac is given. None when not available."""
    if integration_mode("freeradius") not in ("live", "sandbox"):
        return None
    sql = ("SELECT COALESCE(SUM(acctoutputoctets),0), COALESCE(SUM(acctinputoctets),0), COALESCE(SUM(acctsessiontime),0) "
           "FROM radacct WHERE username=%s AND acctstarttime >= %s")
    args = [username, since]
    if mac:
        sql += " AND UPPER(REPLACE(callingstationid, '-', ':')) = %s"
        args.append(mac.upper().replace("-", ":"))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, args)
        down, up, secs = cur.fetchone()
        return {"bytes_in": int(down), "bytes_out": int(up), "session_seconds": int(secs)}


def sign_ins(usernames):
    """Every RADIUS sign-in for these logins: [{user, start, mac, address, open}], oldest first.

    Lets NetPilot notice a code used straight on the router's sign-in page (not through the NetPilot page), so the
    package clock still starts at the first sign-in and the device limit can be checked. [] when not available."""
    usernames = [u for u in usernames if u]
    if not usernames or integration_mode("freeradius") not in ("live", "sandbox"):
        return []
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT username, acctstarttime, callingstationid, framedipaddress, acctstoptime IS NULL "
                    "FROM radacct WHERE username = ANY(%s) ORDER BY acctstarttime", (list(usernames),))
        return [{"user": u, "start": st, "mac": (m or "").replace("-", ":").upper()[:17], "address": str(ip or ""), "open": bool(o)}
                for u, st, m, ip, o in cur.fetchall()]
