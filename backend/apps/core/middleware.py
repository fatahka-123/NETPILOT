"""Captures request context (actor, IP, user agent) so audit logs can be written from services."""
import threading

_local = threading.local()


def get_request():
    return getattr(_local, "request", None)


class RequestContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _local.request = request
        try:
            return self.get_response(request)
        finally:
            _local.request = None


def _public(addr):
    import ipaddress

    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return ip.is_global


def client_ip(request):
    """The visitor's real address.

    Requests reach Django through Render's load balancer and Caddy, which each add the address they received the
    request from to the end of X-Forwarded-For. Anything further left was written by the visitor and can be faked,
    so the answer is the right-most public address in the chain (the one Render's edge saw). Falls back to the
    connection address when there is no public hop (local development, internal health checks)."""
    if request is None:
        return None
    meta = request.META
    hops = [h.strip() for h in (meta.get("HTTP_X_FORWARDED_FOR") or "").split(",") if h.strip()]
    for hop in reversed(hops):
        if _public(hop):
            return hop
    return (hops[-1] if hops else meta.get("REMOTE_ADDR")) or None
