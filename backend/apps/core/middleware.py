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


# Cloudflare's published edge ranges (https://www.cloudflare.com/ips/). Render's onrender.com sits behind
# Cloudflare, so the last public address in X-Forwarded-For is usually a Cloudflare server, not the visitor.
_CLOUDFLARE = ("173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
               "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
               "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
               "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
               "2a06:98c0::/29", "2c0f:f248::/32")
_CF_NETS = None


def _cloudflare(ip):
    global _CF_NETS
    import ipaddress

    if _CF_NETS is None:
        _CF_NETS = [ipaddress.ip_network(n) for n in _CLOUDFLARE]
    return any(ip.version == n.version and ip in n for n in _CF_NETS)


def _public(addr):
    """A public address that isn't one of the proxies in front of NetPilot (Render's balancer, Cloudflare)."""
    import ipaddress

    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return ip.is_global and not _cloudflare(ip)


def client_ip(request):
    """The visitor's real address.

    Requests reach Django through Cloudflare, Render's load balancer and Caddy, which each add the address they
    received the request from to the end of X-Forwarded-For. Anything further left was written by the visitor and
    can be faked, so the answer is the right-most address that isn't one of those proxies. Falls back to the
    connection address when there is no such hop (local development, internal health checks)."""
    if request is None:
        return None
    meta = request.META
    hops = [h.strip() for h in (meta.get("HTTP_X_FORWARDED_FOR") or "").split(",") if h.strip()]
    for hop in reversed(hops):
        if _public(hop):
            return hop
    return (hops[-1] if hops else meta.get("REMOTE_ADDR")) or None
