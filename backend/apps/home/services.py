"""NetPilot Home: device discovery, parental controls, schedules and Wi-Fi changes via the customer's managed router.

Only legitimate device/network metadata is shown (MAC, hostname, IP, online status). NetPilot never inspects or
displays browsing history or encrypted traffic content.
"""
from django.utils import timezone

from apps.core.exceptions import IntegrationError

from .models import DeviceConnectionLog, HouseholdDevice, InternetSchedule


def managed_cpe(customer):
    eq = customer.equipment.filter(equipment_type__in=["router", "cpe"], router__isnull=False, returned_at__isnull=True).select_related("router").first()
    return eq.router if eq else None


def sync_devices(customer):
    router = managed_cpe(customer)
    if not router:
        return {"supported": False, "message": "Device visibility needs a NetPilot-managed home router. "
                                               "Ask support about upgrading your router."}
    from apps.network import mikrotik

    leases = mikrotik.call(router, "dhcp_leases")
    now = timezone.now()
    seen = set()
    simulated = any(l.get("simulated") for l in leases)
    for l in leases:
        mac = (l.get("mac") or "").upper()
        if not mac:
            continue
        seen.add(mac)
        dev, created = HouseholdDevice.objects.get_or_create(customer=customer, mac_address=mac,
                                                             defaults={"first_seen_at": now, "is_simulated": simulated})
        was_online = dev.is_online
        dev.detected_name = (l.get("host") or "")[:120]
        dev.ip_address = l.get("address") or None
        dev.is_online = l.get("status") == "bound"
        dev.last_seen_at = now
        dev.save()
        if dev.is_online != was_online or created:
            DeviceConnectionLog.objects.create(device=dev, event="connected" if dev.is_online else "disconnected", at=now)
        if created:
            for m in customer.family_members.filter(notify_on_new_device=True, user__isnull=False):
                from apps.notifications.services import notify

                notify(m.user, "security_alert", {"message": f"New device joined your Wi-Fi: {dev.display_name}"}, channels=["in_app"])
    HouseholdDevice.objects.filter(customer=customer).exclude(mac_address__in=seen).update(is_online=False)
    return {"supported": True, "devices": len(seen), "simulated": simulated}


def _ros_time(schedule):
    days = ",".join(schedule.days or ["mon", "tue", "wed", "thu", "fri", "sat", "sun"])
    return f"{schedule.start_time:%H:%M:%S}-{schedule.end_time:%H:%M:%S},{days}"


def apply_policies(customer):
    """Compile blocks, pauses and schedules into router firewall rules (tag np-home-<account>)."""
    router = managed_cpe(customer)
    if not router:
        raise IntegrationError("No managed home router for this customer", kind="mikrotik", retryable=False)
    rules = []
    for d in customer.household_devices.select_related("member"):
        if d.is_blocked or (d.member and d.member.is_paused):
            rules.append({"mac": d.mac_address, "time": None, "comment": f"block {d.display_name}"[:60]})
    for s in InternetSchedule.objects.filter(customer=customer, is_active=True, action="block").prefetch_related("devices"):
        devices = list(s.devices.all()) or (list(s.member.devices.all()) if s.member else [])
        for d in devices:
            rules.append({"mac": d.mac_address, "time": _ros_time(s), "comment": f"{s.kind} {d.display_name}"[:60]})
    from apps.network import mikrotik

    result = mikrotik.call(router, "replace_policy_rules", f"np-home-{customer.account_number}", rules)
    try:
        dns = mikrotik.call(router, "replace_dns_rules", f"np-dns-{customer.account_number}", filter_rules(customer))
        if isinstance(result, dict):
            result["content_filter"] = dns
    except IntegrationError as exc:  # e.g. the site agent is older than 2.6
        if isinstance(result, dict):
            result["content_filter"] = {"applied": False, "reason": str(exc)}
    return result


# Family-safe resolvers (these services decide which sites are blocked: adult content, malware, and for CleanBrowsing
# and OpenDNS also mixed content; CleanBrowsing Family also forces safe search on Google, Bing and YouTube).
FILTER_DNS = {"cloudflare_family": "1.1.1.3", "cleanbrowsing_family": "185.228.168.168", "opendns_familyshield": "208.67.222.123"}


def _filter_dns(profile):
    if profile.dns_provider == "custom":
        import ipaddress

        for ip in (profile.custom_dns or []):
            try:
                return str(ipaddress.ip_address(str(ip).strip()))
            except ValueError:
                continue
        return None
    return FILTER_DNS.get(profile.dns_provider)


def filter_rules(customer):
    """Each family member with a content filter: their devices' DNS goes to that filter's resolver."""
    rules = []
    for m in customer.family_members.exclude(filter_profile=None).select_related("filter_profile"):
        ip = _filter_dns(m.filter_profile)
        if not ip:
            continue
        for d in m.devices.all():
            rules.append({"mac": d.mac_address, "dns": ip, "comment": f"filter {d.display_name}"[:60]})
    return rules


def wifi_analysis(readings):
    weak = [r for r in readings if r.get("rssi_dbm") is not None and r["rssi_dbm"] < -70]
    rec = []
    if weak:
        rec.append(f"Weak signal in: {', '.join(r.get('room', '?') for r in weak)}. Place the router centrally and elevated, "
                   "away from metal and thick walls.")
        if len(weak) >= 2:
            rec.append("Multiple weak rooms — a mesh Wi-Fi system (2–3 nodes) is recommended.")
    slow = [r for r in readings if r.get("speed_mbps") is not None and r["speed_mbps"] < 10]
    if slow and not weak:
        rec.append("Signal is fine but speed is low in some rooms — this suggests interference or channel congestion. "
                   "Try the 5 GHz band or change the Wi-Fi channel.")
    return {"weak_rooms": [r.get("room") for r in weak], "recommendations": rec or ["Coverage looks good."],
            "mesh_recommended": len(weak) >= 2}
