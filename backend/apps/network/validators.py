"""Checks on addresses staff type in for routers, so NetPilot's server can't be pointed at itself or the cloud's internal services."""
import ipaddress
import re

from rest_framework.exceptions import ValidationError

_HOST_RE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
BLOCKED_NAMES = {"localhost", "metadata", "metadata.google.internal", "instance-data"}


def validate_router_host(host):
    host = (host or "").strip().rstrip(".")
    if not host:
        raise ValidationError({"host": "Enter the router's IP address or hostname."})
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if not _HOST_RE.match(host) or host.lower() in BLOCKED_NAMES or host.lower().endswith(".localhost"):
            raise ValidationError({"host": "Enter a valid router IP address or hostname."})
        return host
    # Private (10.x, 192.168.x, VPN) addresses are normal for routers; the server itself and cloud metadata are not.
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        raise ValidationError({"host": "That address points at the NetPilot server itself, not a router."})
    return host
