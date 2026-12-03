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
    url = settings.RADIUS["DATABASE_URL"]
    if not url:
        raise IntegrationError("RADIUS_DATABASE_URL is not configured", kind="freeradius", retryable=False)
    import psycopg

    return psycopg.connect(url, connect_timeout=5)


def _write_sql(username, password, group, reply_attrs, enabled):
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM radcheck WHERE username=%s", (username,))
        cur.execute("DELETE FROM radreply WHERE username=%s", (username,))
        cur.execute("DELETE FROM radusergroup WHERE username=%s", (username,))
        cur.execute("INSERT INTO radcheck (username, attribute, op, value) VALUES (%s,'Cleartext-Password',':=',%s)",
                    (username, password))
        if not enabled:
            cur.execute("INSERT INTO radcheck (username, attribute, op, value) VALUES (%s,'Auth-Type',':=','Reject')", (username,))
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


def _delete_sql(username):
    with _connect() as conn, conn.cursor() as cur:
        for table in ("radcheck", "radreply", "radusergroup"):
            cur.execute(f"DELETE FROM {table} WHERE username=%s", (username,))  # noqa: S608 (fixed table names)
        conn.commit()


def upsert_user(username, password, group, rate_limit, *, enabled=True, service="pppoe", static_ip=None,
                session_timeout=None, total_bytes=None):
    mode = integration_mode("freeradius")
    attrs = {"Mikrotik-Rate-Limit": rate_limit}
    if total_bytes:
        # MikroTik data cap: low 32 bits + "gigawords" (multiples of 4 GiB) for bigger bundles.
        attrs["Mikrotik-Total-Limit"] = int(total_bytes) % (2 ** 32)
        attrs["Mikrotik-Total-Limit-Gigawords"] = int(total_bytes) // (2 ** 32)
    if static_ip:
        attrs["Framed-IP-Address"] = static_ip
    if session_timeout:
        attrs["Session-Timeout"] = int(session_timeout)
    with logged_call("freeradius", "upsert_user", mode=mode, request_summary={"username": username, "group": group}) as rec:
        if mode in ("live", "sandbox"):
            _write_sql(username, password, group, attrs, enabled)
            status = "synced"
        elif mode == "demo":
            status = "demo"
        else:
            raise IntegrationError("RADIUS integration disabled", kind="freeradius", retryable=False)
        acct, _ = RadiusAccount.objects.update_or_create(
            username=username,
            defaults={"group": group, "attributes": attrs, "is_enabled": enabled, "service": service,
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


def accounting_usage(username, since):
    """Reads radacct for usage (bytes) since a timestamp. Returns None when not available."""
    if integration_mode("freeradius") not in ("live", "sandbox"):
        return None
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT COALESCE(SUM(acctoutputoctets),0), COALESCE(SUM(acctinputoctets),0), COALESCE(SUM(acctsessiontime),0) "
                    "FROM radacct WHERE username=%s AND acctstarttime >= %s", (username, since))
        down, up, secs = cur.fetchone()
        return {"bytes_in": int(down), "bytes_out": int(up), "session_seconds": int(secs)}
