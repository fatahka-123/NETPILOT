import hashlib
import secrets
from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import decorators, permissions, response, views
from rest_framework import serializers as drf_serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.exceptions import IntegrationError
from apps.core.api import NetPilotViewSet, model_serializer
from apps.core.audit import audit
from apps.core.numbers import to_int
from apps.core.reports import export

from . import changes, mikrotik, monitoring
from .freshness import quiet_text

STALE_NOTE = "No recent report — this status may be out of date"
from .models import ConfigTemplate, SiteCommand, SnmpDevice
from .models import (
    VLAN,
    AccessPoint,
    APController,
    AgentToken,
    AlertRule,
    ConfigChange,
    ConnectionEvent,
    DistributionNode,
    MetricSample,
    NetworkAlert,
    NetworkIncident,
    NetworkInterface,
    PPPoEAccount,
    ProvisioningJob,
    RadiusAccount,
    Router,
    StarlinkTerminal,
    Subnet,
    UsageRecord,
)
from .serializers import (
    AccessPointSerializer,
    APControllerSerializer,
    AgentTokenSerializer,
    AlertRuleSerializer,
    ConfigChangeSerializer,
    ConnectionEventSerializer,
    DistributionNodeSerializer,
    IncidentUpdateSerializer,
    NetworkAlertSerializer,
    NetworkIncidentSerializer,
    NetworkInterfaceSerializer,
    PPPoEAccountSerializer,
    ProvisioningJobSerializer,
    PublicIncidentSerializer,
    RadiusAccountSerializer,
    RouterSerializer,
    StarlinkTerminalSerializer,
    SubnetSerializer,
    UsageRecordSerializer,
    VLANSerializer,
)
from .services import topology



def bucketed_series(qs, hours, points=None):
    """Graph series with at most `points` readings each (default 288: one per 5 minutes over a day). Readings are
    averaged per step, so a day of per-minute samples doesn't send (and make the browser draw) thousands of points."""
    points = max(10, min(to_int(points, 288), 2000))
    step = max(60.0, hours * 3600 / points)
    buckets = {}
    for metric, at, value, simulated in qs.values_list("metric", "recorded_at", "value", "is_simulated").iterator():
        b = buckets.setdefault((metric, int(at.timestamp() // step)), [at, 0.0, 0, False])
        b[1] += value or 0
        b[2] += 1
        b[3] = b[3] or simulated
    series = {}
    for (metric, _), (at, total, n, simulated) in sorted(buckets.items()):
        series.setdefault(metric, []).append({"t": at, "v": round(total / n, 3), "simulated": simulated})
    return series

class NetworkViewSet(NetPilotViewSet):
    module = "network"
    audit_category = "network"


class DistributionNodeViewSet(NetworkViewSet):
    queryset = DistributionNode.objects.select_related("parent", "coverage_zone")
    serializer_class = DistributionNodeSerializer
    filterset_fields = ["node_type", "status", "coverage_zone", "parent"]
    search_fields = ["name", "code"]


class StarlinkTerminalViewSet(NetworkViewSet):
    queryset = StarlinkTerminal.objects.select_related("node")
    serializer_class = StarlinkTerminalSerializer

    @decorators.action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        t = self.get_object()
        hours = to_int(request.query_params.get("hours"), 24)
        qs = MetricSample.objects.filter(source_type="starlink", source_id=t.pk,
                                         recorded_at__gte=timezone.now() - timedelta(hours=hours)).order_by("recorded_at")
        series = bucketed_series(qs, hours, request.query_params.get("points"))
        interruptions = NetworkAlert.objects.filter(terminal=t, kind="upstream",
                                                    created_at__gte=timezone.now() - timedelta(hours=hours)).count()
        return response.Response({"series": series, "interruptions": interruptions,
                                  "unavailable_metrics": t.unavailable_metrics,
                                  "last_action": (t.latest_metrics or {}).get("last_action")})

    @decorators.action(detail=True, methods=["post"])
    def control(self, request, pk=None):
        """Restart, stow or unstow the dish (through the site agent next to it)."""
        _need(request, "network.provision", "restart or stow the Starlink dish")  # same right as restarting routers/APs
        from .devices_extra import ActionError, starlink_action

        try:
            return response.Response(starlink_action(self.get_object(), str(request.data.get("action") or ""), by=request.user))
        except ActionError as exc:
            raise ValidationError({"detail": str(exc)})


class RouterViewSet(NetworkViewSet):
    queryset = Router.objects.select_related("node", "parent")
    serializer_class = RouterSerializer
    filterset_fields = ["role", "status", "node", "is_managed", "is_demo"]
    search_fields = ["name", "host", "serial_number", "identity"]

    @decorators.action(detail=True, methods=["post"])
    def poll(self, request, pk=None):
        return response.Response(monitoring.poll_router(self.get_object()))

    @decorators.action(detail=True, methods=["get", "post"])
    def upkeep(self, request, pk=None):
        """RouterOS updates and firmware. GET: last check and recent jobs. POST {action: check|install|firmware}."""
        from . import devices_extra

        r = self.get_object()
        if request.method == "GET":
            return response.Response(devices_extra.upkeep_state(r))
        action = str(request.data.get("action") or "")
        _need(request, "network.manage", "update routers")
        fn = {"check": devices_extra.check_update, "install": devices_extra.install_update,
              "firmware": devices_extra.firmware_upgrade}.get(action)
        if not fn:
            raise ValidationError({"action": "Choose check, install or firmware."})
        try:
            return response.Response(fn(r, by=request.user))
        except IntegrationError as exc:
            raise ValidationError({"detail": str(exc)})

    # --- Deleting a router: owner / super admin only, never while customers depend on it -----------------------
    @staticmethod
    def _delete_report(router):
        """What deleting this router would affect. 'blockers' must be moved first; 'removed' goes with the router."""
        from apps.hotspot.models import HotspotLocation
        from apps.ops.models import OLT
        from apps.subscriptions.models import Subscription

        from .models import PPPoEAccount

        subs = Subscription.objects.filter(router=router).exclude(status="cancelled")
        accts = PPPoEAccount.objects.filter(router=router).exclude(subscription__status="cancelled")
        customers = subs.values("customer").distinct().count() or accts.values("subscription__customer").distinct().count()
        blockers = []
        if subs.exists() or accts.exists():
            blockers.append({"kind": "customers", "count": customers,
                             "label": f"{customers} customer(s) get their internet through this router",
                             "fix": "Move them to another router first (Bulk actions → Move to another router)."})
        venues = HotspotLocation.objects.filter(router=router).count()
        if venues:
            blockers.append({"kind": "hotspot_venues", "count": venues, "label": f"{venues} hotspot venue(s) use this router",
                             "fix": "Pick another router for each venue first (Hotspot → Locations)."})
        olts = OLT.objects.filter(router=router).count()
        if olts:
            blockers.append({"kind": "olts", "count": olts, "label": f"{olts} fibre OLT(s) sit behind this router",
                             "fix": "Point each OLT at another router first (Devices → OLTs)."})
        removed = [x for x in (
            ("waiting instructions", router.commands.count()), ("saved backups", router.config_backups.count()),
            ("alerts", router.alerts.count()), ("interfaces", router.interfaces.count()), ("change records", router.config_changes.count()),
        ) if x[1]]
        return {"id": router.pk, "name": router.name, "can_delete": not blockers, "blockers": blockers,
                "removed": [{"label": k, "count": n} for k, n in removed],
                "child_routers": Router.objects.filter(parent=router).count()}

    def _owner_only(self, request):
        from apps.ops.services import is_owner

        if not is_owner(request.user):
            raise PermissionDenied("Only the owner or a super admin can delete a router.")

    @decorators.action(detail=True, methods=["get"], url_path="delete-check")
    def delete_check(self, request, pk=None):
        self._owner_only(request)
        return response.Response(self._delete_report(self.get_object()))

    def destroy(self, request, *args, **kwargs):
        self._owner_only(request)
        router = self.get_object()
        typed = str(request.data.get("confirm_name") or request.query_params.get("confirm_name") or "").strip()
        if typed != router.name:
            raise ValidationError({"confirm_name": f"Type the router's name exactly ({router.name}) to confirm."})
        report = self._delete_report(router)
        if not report["can_delete"]:
            return response.Response({"detail": "This router can't be deleted yet: " + "; ".join(
                f"{b['label']}. {b['fix']}" for b in report["blockers"]), "blockers": report["blockers"]}, status=409)
        audit("router.deleted", category="network", target=router, actor=request.user, request=request,
              metadata={"name": router.name, "host": router.host, "removed": report["removed"]})
        router.delete()
        return response.Response(status=204)

    @decorators.action(detail=True, methods=["post"])
    def test_connection(self, request, pk=None):
        router = self.get_object()
        try:
            ident = mikrotik.call(router, "identity")
            router.identity = str(ident)[:100]
            router.save(update_fields=["identity"])
            return response.Response({"ok": True, "identity": ident, "simulated": mikrotik.client_for(router).simulated})
        except Exception as exc:  # noqa: BLE001
            return response.Response({"ok": False, "error": str(exc)})

    @decorators.action(detail=True, methods=["get"])
    def lockdown_script(self, request, pk=None):
        """Close the router's admin to customers (paid or not) — no secrets in it."""
        from django.http import HttpResponse

        from .router_setup import lockdown_script

        if not request.user.has_code("network.manage"):
            raise PermissionDenied("Only network managers can download router scripts.")
        router = self.get_object()
        resp = HttpResponse(lockdown_script(router), content_type="text/plain; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="netpilot-lockdown-{router.pk}.rsc"'
        return resp

    @decorators.action(detail=True, methods=["get"])
    def setup_script(self, request, pk=None):
        """RouterOS commands that set this router up end to end (Starlink WAN, RADIUS tunnel, PPPoE). No secrets."""
        from django.http import HttpResponse

        from .router_setup import core_router_script

        if not request.user.has_code("network.manage"):
            raise PermissionDenied("Only network managers can download router setup.")
        router = self.get_object()
        resp = HttpResponse(core_router_script(router), content_type="text/plain; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="netpilot-router-{router.pk}.rsc"'
        return resp

    @decorators.action(detail=True, methods=["get"])
    def sessions(self, request, pk=None):
        router = self.get_object()
        return response.Response({"pppoe": mikrotik.call(router, "active_ppp"),
                                  "hotspot": mikrotik.call(router, "active_hotspot")})

    @decorators.action(detail=True, methods=["get"])
    def metrics(self, request, pk=None):
        router = self.get_object()
        hours = to_int(request.query_params.get("hours"), 24)
        qs = MetricSample.objects.filter(source_type="router", source_id=router.pk,
                                         recorded_at__gte=timezone.now() - timedelta(hours=hours)).order_by("recorded_at")
        series = bucketed_series(qs, hours, request.query_params.get("points"))
        return response.Response({"series": series, "availability_30d": monitoring.availability("router", router.pk)})

    @decorators.action(detail=True, methods=["post"])
    def ping(self, request, pk=None):
        address = request.data.get("address", "")
        import ipaddress

        try:
            ipaddress.ip_address(address)
        except ValueError:
            raise ValidationError({"address": "Enter a valid IP address."})
        return response.Response(mikrotik.call(self.get_object(), "ping", address, 4))


class AccessPointViewSet(NetworkViewSet):
    queryset = AccessPoint.objects.select_related("router", "node", "location", "controller")
    serializer_class = AccessPointSerializer
    filterset_fields = ["status", "router", "node", "vendor", "purpose", "location", "controller"]
    search_fields = ["name", "ssid", "mac_address", "ip_address"]

    @decorators.action(detail=False, methods=["get"])
    def summary(self, request):
        from django.db.models import Q, Count

        qs = self.get_queryset()
        by = {r["status"]: r["n"] for r in qs.filter(monitoring_enabled=True).values("status").annotate(n=Count("id"))}
        from .ap_monitor import FULL_AT

        full = sum(1 for a in qs.filter(status="online", max_clients__gt=0) if a.connected_clients >= FULL_AT * a.max_clients)
        return response.Response({"total": qs.count(), "online": by.get("online", 0), "offline": by.get("offline", 0),
                                  "unknown": by.get("unknown", 0) + by.get("degraded", 0), "nearly_full": full,
                                  "brand_not_chosen": qs.filter(vendor="").count(),
                                  # Only APs whose devices are really counted (MikroTik, or read through a controller) — same as the list shows.
                                  "devices_connected": sum(a.connected_clients for a in qs.filter(status="online").filter(Q(vendor="mikrotik") | Q(checked_via="controller")))})

    @decorators.action(detail=False, methods=["post"], url_path="check-now")
    def check_now(self, request):
        from .ap_monitor import poll_all

        if not request.user.has_code("network.view"):
            raise PermissionDenied("You don't have permission to check access points.")
        return response.Response(poll_all())

    @decorators.action(detail=True, methods=["post"])
    def restart(self, request, pk=None):
        from .ap_monitor import restart

        if not request.user.has_code("network.provision"):
            raise PermissionDenied("You don't have permission to restart access points.")
        ap = self.get_object()
        try:
            result = restart(ap, request.user)
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})
        except IntegrationError as exc:
            raise ValidationError({"detail": f"Restart didn't go through: {exc}"})
        how = "through its controller" if result["how"] == "controller" else f"by switching {ap.router_port} off and on"
        return response.Response({"detail": f"{ap.name} is restarting ({how}). It should be back within 2 minutes.", **result})


def request_is_owner(user):
    return user.role in ("isp_owner", "super_admin") or user.has_code("permissions.manage")


class APControllerViewSet(NetworkViewSet):
    """UniFi / Omada controllers that NetPilot reads access point status from (and restarts through)."""

    queryset = APController.objects.all()
    serializer_class = APControllerSerializer
    filterset_fields = ["vendor"]

    @decorators.action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        from .ap_monitor import test_controller

        try:
            r = test_controller(self.get_object())
        except IntegrationError as exc:
            raise ValidationError({"detail": str(exc)})
        audit("network.controller_tested", category="network", target=self.get_object(), metadata={"devices": r["devices"]})
        return response.Response({"detail": f"Connected — the controller sees {r['devices']} device(s).", **r})

    @decorators.action(detail=True, methods=["get"])
    def devices(self, request, pk=None):
        """What the controller / cloud sees right now, and which of those are already access points in NetPilot."""
        from .ap_monitor import _norm_mac, controller_client

        c = self.get_object()
        try:
            devs = controller_client(c).devices()
        except (IntegrationError, ValueError, Exception) as exc:  # noqa: BLE001 — show the reason, never crash the page
            c.last_error = str(exc)[:255]
            c.save(update_fields=["last_error", "updated_at"])
            raise ValidationError({"detail": f"Couldn't read the devices: {exc}"})
        c.last_ok_at, c.last_error = timezone.now(), ""
        c.save(update_fields=["last_ok_at", "last_error", "updated_at"])
        known = {_norm_mac(m): (pk_, name) for pk_, m, name in AccessPoint.objects.exclude(mac_address="").values_list("pk", "mac_address", "name")}
        rows = []
        for mac, d in sorted(devs.items(), key=lambda kv: (not kv[1].get("online"), str(kv[1].get("name") or ""))):
            ap = known.get(mac)
            rows.append({"mac": mac, "name": d.get("name") or mac, "model": d.get("model") or "", "online": bool(d.get("online")),
                         "clients": d.get("clients"), "ip": d.get("ip"), "firmware": d.get("firmware"),
                         "access_point": ap[0] if ap else None, "access_point_name": ap[1] if ap else None})
        return response.Response({"results": rows, "count": len(rows)})

    @decorators.action(detail=True, methods=["post"], url_path="import")
    def import_devices(self, request, pk=None):
        """Add the chosen controller devices as access points (watched every 2 minutes, shown in Devices)."""
        self.require("network.manage")
        from .ap_monitor import _norm_mac, controller_client

        c = self.get_object()
        macs = {_norm_mac(m) for m in (request.data.get("macs") or []) if _norm_mac(m)}
        if not macs:
            raise ValidationError({"macs": "Pick at least one device."})
        purpose = request.data.get("purpose") or "hotspot"
        if purpose not in dict(AccessPoint.PURPOSE_CHOICES):
            raise ValidationError({"purpose": "Pick hotspot, home or both."})
        location = None
        if request.data.get("location"):
            from apps.hotspot.models import HotspotLocation

            location = HotspotLocation.objects.filter(pk=request.data["location"]).first()
        try:
            devs = controller_client(c).devices()
        except Exception as exc:  # noqa: BLE001
            raise ValidationError({"detail": f"Couldn't read the devices: {exc}"})
        have = {_norm_mac(m) for m in AccessPoint.objects.exclude(mac_address="").values_list("mac_address", flat=True)}
        made = []
        for mac in sorted(macs):
            d = devs.get(mac)
            if not d or mac in have:
                continue
            ap = AccessPoint.objects.create(name=(d.get("name") or mac)[:100], vendor=c.vendor, controller=c, mac_address=mac,
                                            ip_address=d.get("ip") or None, make_model=(d.get("model") or "")[:80], purpose=purpose,
                                            location=location, status="online" if d.get("online") else "offline",
                                            connected_clients=int(d.get("clients") or 0), firmware=(d.get("firmware") or "")[:60])
            made.append(ap.name)
        audit("network.controller_import", category="network", target=c, metadata={"imported": made})
        return response.Response({"imported": len(made), "names": made,
                                  "detail": f"Added {len(made)} access point(s). They now appear in Devices and are watched every 2 minutes."
                                  if made else "Nothing new to add — those devices are already in NetPilot."})

    @decorators.action(detail=True, methods=["get"])
    def hotspot(self, request, pk=None):
        """What to enter in Omada / Ruijie so their Wi-Fi uses NetPilot's paid portal: the portal link per venue and
        NetPilot's RADIUS server (which only lets in people who paid or used a valid code)."""
        from django.conf import settings

        from apps.hotspot.models import HotspotLocation

        c = self.get_object()
        site = settings.PUBLIC_SITE_URL
        aps = AccessPoint.objects.filter(controller=c)
        venues = []
        for loc in HotspotLocation.objects.order_by("name"):
            n = aps.filter(location=loc).count()
            venues.append({"id": loc.pk, "name": loc.name, "portal_url": f"{site}/wifi/{loc.slug}", "access_points": n})
        owner = request.user.has_code("permissions.manage")
        from apps.core.integrations import integration_mode

        from . import radius_server

        sec = radius_server.nas_secret()
        return response.Response({
            "vendor": c.vendor, "venues": venues, "unlinked_access_points": aps.filter(location=None).count(),
            "radius": {"host": radius_server.public_host(), "auth_port": 1812, "acct_port": 1813,
                       "secret": sec if owner else "", "secret_set": bool(sec), "live": integration_mode("freeradius") == "live"},
        })

    def perform_update(self, serializer):
        # Switching automatic setup on is the owner's decision (it changes the controller's configuration).
        if "push_enabled" in serializer.validated_data and serializer.validated_data["push_enabled"] != serializer.instance.push_enabled \
                and not request_is_owner(self.request.user):
            raise PermissionDenied("Only the owner can switch automatic setup on or off.")
        super().perform_update(serializer)

    @decorators.action(detail=True, methods=["post"])
    def push(self, request, pk=None):
        """Automatic setup. {"action": "hotspot" | "wan" | "static", "dry_run": true} — dry_run only shows the calls."""
        from .controller_push import PushError, run

        dry = request.data.get("dry_run", True) not in (False, "false", 0, "0")
        if not dry:
            self.require("network.manage")
        try:
            return response.Response(run(self.get_object(), request.data.get("action"), dry_run=dry, by=request.user))
        except PushError as exc:
            raise ValidationError({"detail": str(exc)})

    @decorators.action(detail=True, methods=["get"], url_path="push-runs")
    def push_runs(self, request, pk=None):
        rows = self.get_object().push_runs.select_related("by")[:30]
        return response.Response([{"id": r.pk, "action": r.action, "dry_run": r.dry_run, "status": r.status, "steps": r.steps,
                                   "by": getattr(r.by, "email", ""), "at": r.created_at} for r in rows])

    @decorators.action(detail=True, methods=["get"], url_path="push-defaults")
    def push_defaults(self, request, pk=None):
        from .controller_push import DEFAULTS, reservations

        c = self.get_object()
        return response.Response({"defaults": DEFAULTS.get(c.vendor, {}), "custom": c.push_steps or {},
                                  "static_customers": len(reservations())})

    @decorators.action(detail=True, methods=["get"])
    def events(self, request, pk=None):
        from apps.core.models import AuditLog

        c = self.get_object()
        rows = AuditLog.objects.filter(target_type=c._meta.label, target_id=str(c.pk)).order_by("-created_at")[:100]
        return response.Response([{"id": a.pk, "at": a.created_at, "action": a.action, "by": a.actor_label, "metadata": a.metadata, "changes": a.changes}
                                  for a in rows])


class NetworkInterfaceViewSet(NetworkViewSet):
    queryset = NetworkInterface.objects.select_related("router")
    serializer_class = NetworkInterfaceSerializer
    http_method_names = ["get"]
    filterset_fields = ["router", "is_running"]


class VLANViewSet(NetworkViewSet):
    queryset = VLAN.objects.select_related("router")
    serializer_class = VLANSerializer
    filterset_fields = ["router", "purpose"]


class SubnetViewSet(NetworkViewSet):
    queryset = Subnet.objects.all()
    serializer_class = SubnetSerializer
    filterset_fields = ["router", "purpose"]


class PPPoEAccountViewSet(NetworkViewSet):
    queryset = PPPoEAccount.objects.select_related("subscription__customer", "router")
    serializer_class = PPPoEAccountSerializer
    http_method_names = ["get", "head", "options"]
    filterset_fields = ["router", "sync_status", "is_enabled"]
    search_fields = ["username", "subscription__customer__account_number"]
    owner_field = "subscription__customer__user"
    owner_actions = {"list", "retrieve", "credentials"}

    @decorators.action(detail=True, methods=["get"])
    def credentials(self, request, pk=None):
        """Reveal PPPoE password to the owner or to staff with network.provision (audited)."""
        acct = self.get_object()
        if not (request.user.has_code("network.provision") or self.is_owner(request.user, acct)):
            raise PermissionDenied()
        audit("network.credentials_viewed", category="data_access", target=acct)
        return response.Response({"username": acct.username, "password": acct.password})


class RadiusAccountViewSet(NetworkViewSet):
    queryset = RadiusAccount.objects.all()
    serializer_class = RadiusAccountSerializer
    http_method_names = ["get"]
    search_fields = ["username"]


class UsageRecordViewSet(NetworkViewSet):
    queryset = UsageRecord.objects.select_related("subscription")
    serializer_class = UsageRecordSerializer
    http_method_names = ["get"]
    owner_field = "subscription__customer__user"
    filterset_fields = ["subscription"]


class ConnectionEventViewSet(NetworkViewSet):
    queryset = ConnectionEvent.objects.select_related("subscription")
    serializer_class = ConnectionEventSerializer
    http_method_names = ["get"]
    owner_field = "subscription__customer__user"
    filterset_fields = ["subscription", "event"]


class AlertRuleViewSet(NetworkViewSet):
    queryset = AlertRule.objects.all()
    serializer_class = AlertRuleSerializer


class NetworkAlertViewSet(NetworkViewSet):
    queryset = NetworkAlert.objects.select_related("router", "terminal", "access_point")
    serializer_class = NetworkAlertSerializer
    filterset_fields = ["kind", "severity", "router", "is_acknowledged"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("open") == "true":
            qs = qs.filter(resolved_at__isnull=True)
        return qs

    @decorators.action(detail=True, methods=["post"])
    def acknowledge(self, request, pk=None):
        a = self.get_object()
        a.is_acknowledged, a.acknowledged_by = True, request.user
        a.save()
        return response.Response(NetworkAlertSerializer(a).data)

    @decorators.action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        a = self.get_object()
        a.resolved_at = timezone.now()
        a.save()
        return response.Response(NetworkAlertSerializer(a).data)


class NetworkIncidentViewSet(NetworkViewSet):
    queryset = NetworkIncident.objects.prefetch_related("affected_zones", "updates")
    serializer_class = NetworkIncidentSerializer
    filterset_fields = ["status", "severity", "is_planned"]
    search_fields = ["reference", "title"]
    public_actions = {"status_page"}

    def perform_create(self, serializer):
        inc = serializer.save(reference=monitoring.next_incident_reference())
        self._count(inc)
        audit("network.incident_open", category="network", target=inc)
        from apps.support.desk import on_outage

        on_outage(inc, True)

    def perform_update(self, serializer):
        self._count(serializer.save())

    @staticmethod
    def _count(inc):
        """Customers on the incident's routers/sites/areas — shown in the list before anyone is messaged."""
        from .care import audience

        n = audience(inc)
        if n != inc.affected_customer_count:
            NetworkIncident.objects.filter(pk=inc.pk).update(affected_customer_count=n)

    @decorators.action(detail=True, methods=["post"])
    def add_update(self, request, pk=None):
        inc = self.get_object()
        s = IncidentUpdateSerializer(data={**request.data, "incident": inc.pk})
        s.is_valid(raise_exception=True)
        upd = s.save(author=request.user)
        inc.status = upd.status
        if upd.status == "resolved":
            inc.resolved_at = timezone.now()
        inc.save()
        if upd.notify_customers:
            template = "network_restored" if upd.status == "resolved" else "incident_update"
            monitoring.notify_incident(inc, template)
        if upd.status == "resolved":
            from apps.subscriptions.services import apply_outage_credits

            apply_outage_credits(inc)
            from apps.support.desk import on_outage

            on_outage(inc, False)
        return response.Response(NetworkIncidentSerializer(inc).data)

    @decorators.action(detail=True, methods=["get"])
    def audience(self, request, pk=None):
        """How many customers a message about this incident would reach (shown before sending)."""
        from .care import audience

        inc = self.get_object()
        return response.Response({"customers": audience(inc), "notify_at": inc.notify_at, "held": inc.messages_held,
                                  "told_at": inc.customers_notified_at})

    @decorators.action(detail=True, methods=["post"], url_path="hold")
    def hold_messages(self, request, pk=None):
        """Hold (or release) this incident's automatic customer messages."""
        from .care import hold

        if not request.user.has_code("network.manage"):
            raise PermissionDenied("Only network managers can hold outage messages.")
        inc = hold(self.get_object(), request.data.get("held", True) not in (False, "false", 0, "0"), request.user)
        return response.Response(NetworkIncidentSerializer(inc).data)

    @decorators.action(detail=True, methods=["post"])
    def notify(self, request, pk=None):
        inc = self.get_object()
        count = monitoring.notify_incident(inc, "service_interruption" if inc.status != "resolved" else "network_restored")
        return response.Response({"notified_customers": count})

    @decorators.action(detail=False, methods=["get"], permission_classes=[permissions.AllowAny])
    def status_page(self, request):
        """Public network status: ongoing incidents, planned maintenance, recent restorations."""
        week = timezone.now() - timedelta(days=7)
        qs = NetworkIncident.objects.filter(is_public=True).prefetch_related("affected_zones", "updates")
        active = qs.exclude(status="resolved")
        return response.Response({
            "overall": "major_outage" if active.filter(severity="critical", is_planned=False).exists()
            else ("partial_outage" if active.filter(is_planned=False).exists() else "operational"),
            "active": PublicIncidentSerializer(active.filter(is_planned=False), many=True).data,
            "planned": PublicIncidentSerializer(active.filter(is_planned=True), many=True).data,
            "recently_resolved": PublicIncidentSerializer(qs.filter(status="resolved", resolved_at__gte=week)[:10], many=True).data,
        })

    @decorators.action(detail=False, methods=["get"])
    def report(self, request):
        qs = self.filter_queryset(self.get_queryset())[:2000]
        return export(request, "incidents", "Network incident history",
                      ["Ref", "Title", "Severity", "Status", "Started", "Resolved", "Customers"],
                      ((i.reference, i.title, i.severity, i.status, i.started_at, i.resolved_at, i.affected_customer_count) for i in qs))


class ConfigChangeViewSet(NetworkViewSet):
    queryset = ConfigChange.objects.select_related("router", "requested_by", "approved_by")
    serializer_class = ConfigChangeSerializer
    filterset_fields = ["status", "router", "is_disruptive"]
    manage_code = "network.change"

    def perform_create(self, serializer):
        changes.validate_change(serializer.validated_data["change_type"], serializer.validated_data["payload"])
        c = serializer.save(requested_by=self.request.user)
        audit("network.change_requested", category="network", target=c)

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self.require("network.change")
        changes.approve(self.get_object(), request.user)
        return response.Response(ConfigChangeSerializer(self.get_object()).data)

    @decorators.action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        self.require("network.change")
        return response.Response(ConfigChangeSerializer(changes.apply(self.get_object(), request.user)).data)

    @decorators.action(detail=True, methods=["post"])
    def rollback(self, request, pk=None):
        self.require("network.change")
        c = self.get_object()
        changes.rollback(c, request.user)
        return response.Response(ConfigChangeSerializer(c).data)


class ProvisioningJobViewSet(NetworkViewSet):
    queryset = ProvisioningJob.objects.select_related("subscription")
    serializer_class = ProvisioningJobSerializer
    http_method_names = ["get", "post"]
    filterset_fields = ["status", "action", "subscription"]

    def create(self, request, *args, **kwargs):
        raise ValidationError("Provisioning jobs are created by subscription actions.")

    @decorators.action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        self.require("network.provision")
        job = self.get_object()
        from . import provisioning

        new = getattr(provisioning, job.action if job.action != "fup" else "change_profile")(job.subscription)
        return response.Response(ProvisioningJobSerializer(new).data)


class AgentTokenViewSet(NetworkViewSet):
    queryset = AgentToken.objects.all()
    serializer_class = AgentTokenSerializer
    manage_code = "network.change"

    def create(self, request, *args, **kwargs):
        self.require("network.change")
        raw = "npa_" + secrets.token_urlsafe(32)
        tok = AgentToken.objects.create(name=request.data.get("name", "edge agent")[:100],
                                        node_id=request.data.get("node") or None,
                                        token_hash=hashlib.sha256(raw.encode()).hexdigest())
        audit("network.agent_token_created", category="network", target=tok)
        return response.Response({**AgentTokenSerializer(tok).data, "token": raw,
                                  "note": "Copy this token now — it will not be shown again."}, status=201)


class ConfigTemplateViewSet(NetworkViewSet):
    """Standard settings written once and sent to many routers. Preview first; sending needs network.manage."""

    queryset = ConfigTemplate.objects.all()
    serializer_class = model_serializer(ConfigTemplate, read_only=("created_by",))
    search_fields = ["name", "description"]

    def perform_create(self, serializer):
        self._check(serializer.validated_data.get("body", ""))
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        self._check(serializer.validated_data.get("body", serializer.instance.body))
        serializer.save()

    def _check(self, body):
        _need(self.request, "network.manage", "write router templates")
        from .routeros_jobs import check_template

        problems = check_template(body)
        if problems:
            raise ValidationError({"body": problems})

    @decorators.action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        """{routers: [ids], confirm: true} — without confirm it only shows what would be sent."""
        _need(request, "network.manage", "send settings to routers")
        from .devices_extra import ActionError, apply_template, routers_for

        try:
            return response.Response(apply_template(self.get_object(), routers_for(request.data.get("routers") or []),
                                                    by=request.user, dry_run=not request.data.get("confirm")))
        except ActionError as exc:
            raise ValidationError({"detail": str(exc)})


class SnmpDeviceSerializer(drf_serializers.ModelSerializer):
    community = drf_serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_community = drf_serializers.SerializerMethodField()
    kind_label = drf_serializers.CharField(source="get_kind_display", read_only=True)
    profile_label = drf_serializers.CharField(source="get_profile_display", read_only=True)
    node_name = drf_serializers.CharField(source="node.name", default="", read_only=True)

    class Meta:
        model = SnmpDevice
        exclude = ["_community"]
        read_only_fields = ["public_id", "created_at", "updated_at", "status", "readings", "problem", "last_error",
                            "last_seen_at", "last_checked_at"]

    def get_has_community(self, obj):
        return bool(obj._community)

    def validate(self, attrs):
        if attrs.get("reach", getattr(self.instance, "reach", "agent")) == "agent" and not attrs.get("node", getattr(self.instance, "node", None)) \
                and not attrs.get("is_demo", getattr(self.instance, "is_demo", False)):
            raise ValidationError({"node": "Pick the site: its agent reads this device."})
        extra = attrs.get("extra_oids")
        if extra is not None and (not isinstance(extra, dict) or not all(isinstance(v, str) and v.strip(".").replace(".", "").isdigit()
                                                                          for v in extra.values())):
            raise ValidationError({"extra_oids": 'Use {"Label": "1.3.6.1..."}.'})
        return attrs

    def create(self, validated):
        c = validated.pop("community", "") or "public"
        obj = super().create(validated)
        obj.community = c
        obj.save(update_fields=["_community"])
        return obj

    def update(self, instance, validated):
        c = validated.pop("community", None)
        obj = super().update(instance, validated)
        if c:
            obj.community = c
            obj.save(update_fields=["_community"])
        return obj


class SnmpDeviceViewSet(NetworkViewSet):
    """Wireless links, switches and UPS / battery systems watched over SNMP."""

    queryset = SnmpDevice.objects.select_related("node", "router")
    serializer_class = SnmpDeviceSerializer
    filterset_fields = ["kind", "profile", "node", "status"]
    search_fields = ["name", "host", "link_peer"]

    def perform_create(self, serializer):
        _need(self.request, "network.manage", "add devices")
        obj = serializer.save()
        audit("network.snmp_device_added", category="network", target=obj, metadata={"kind": obj.kind, "profile": obj.profile})

    def perform_update(self, serializer):
        _need(self.request, "network.manage", "change devices")
        serializer.save()

    def perform_destroy(self, instance):
        _need(self.request, "network.manage", "remove devices")
        audit("network.snmp_device_removed", category="network", target=instance)
        instance.delete()

    @decorators.action(detail=True, methods=["post"])
    def check(self, request, pk=None):
        from apps.ops.snmp import SnmpClient, SnmpError

        from . import snmp_devices

        d = self.get_object()
        if d.reach == "agent" and not d.is_demo:
            return response.Response({"detail": "The site agent reads it every minute: fresh readings appear here shortly.",
                                      "device": self.get_serializer(d).data})
        if d.is_demo:
            snmp_devices.record(d, True, snmp_devices._demo_raw(d))
        else:
            try:
                snmp_devices.record(d, True, snmp_devices.read(SnmpClient(d.host, d.snmp_port, d.community, timeout=3), snmp_devices.plan(d)))
            except (SnmpError, OSError, ValueError) as exc:
                snmp_devices.record(d, False, error=str(exc))
        d.refresh_from_db()
        return response.Response({"detail": d.problem or d.last_error or "Answered — all fine.", "device": self.get_serializer(d).data})


class SiteCommandViewSet(NetworkViewSet):
    """What the site agents were asked to do (OLT command lines, dish restarts) and what came back."""

    queryset = SiteCommand.objects.select_related("node", "by")
    serializer_class = model_serializer(SiteCommand, exclude=["args"], extra={
        "node_name": drf_serializers.CharField(source="node.name", default="", read_only=True),
        "by_name": drf_serializers.CharField(source="by.__str__", default="", read_only=True)})
    filterset_fields = ["status", "action", "node", "key"]
    http_method_names = ["get", "head", "options"]


class OverviewView(views.APIView):
    def get(self, request):
        if not request.user.has_code("network.view"):
            raise PermissionDenied()
        return response.Response(monitoring.network_overview(hide_samples=request.query_params.get("samples") == "hide"))


class TopologyView(views.APIView):
    def get(self, request):
        if not request.user.has_code("network.view"):
            raise PermissionDenied()
        return response.Response(topology())


class NetworkReportView(views.APIView):
    def get(self, request):
        if not request.user.has_code("network.view"):
            raise PermissionDenied()
        period = request.query_params.get("period", "daily")
        days = {"daily": 1, "weekly": 7, "monthly": 30}.get(period, 1)
        since = timezone.now() - timedelta(days=days)
        rows = []
        for r in Router.objects.all():
            samples = MetricSample.objects.filter(source_type="router", source_id=r.pk, recorded_at__gte=since)
            cpu = [s.value for s in samples if s.metric == "cpu"]
            rx = [s.value for s in samples if s.metric == "rx_bps"]
            rows.append((r.name, r.status, round(sum(cpu) / len(cpu), 1) if cpu else "", round(max(rx) / 1e6, 1) if rx else "",
                         monitoring.availability("router", r.pk, days),
                         NetworkAlert.objects.filter(router=r, created_at__gte=since).count()))
        return export(request, f"network-{period}", f"Network performance — {period}",
                      ["Router", "Status", "Avg CPU %", "Peak Mbps", "Availability %", "Alerts"], rows)


class AgentIngestView(views.APIView):
    """Edge agents push Starlink/router metrics: Authorization: Agent <token>."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        if not header.startswith("Agent "):
            return response.Response({"detail": "Missing agent token"}, status=401)
        tok = AgentToken.objects.filter(token_hash=hashlib.sha256(header[6:].strip().encode()).hexdigest(), is_active=True).first()
        if not tok:
            return response.Response({"detail": "Invalid agent token"}, status=401)
        tok.last_used_at = timezone.now()
        tok.save(update_fields=["last_used_at"])
        from .agent import handle_report

        conversation = handle_report(tok, request.data)
        accepted = 0
        for item in request.data.get("starlink", []):
            t = StarlinkTerminal.objects.filter(pk=item.get("terminal_id")).first()
            if t and (tok.node_id is None or t.node_id == tok.node_id):
                monitoring.ingest_starlink(t, item.get("metrics", {}), simulated=False)
                accepted += 1
        touched = set()
        for item in request.data.get("usage", []):
            from apps.subscriptions.models import Subscription

            subs = Subscription.objects.filter(pppoe__username=str(item.get("username") or ""))
            if tok.node_id:  # a site's agent may only report usage for customers on that site's routers
                subs = subs.filter(pppoe__router__node_id=tok.node_id)
            sub = subs.first()
            try:
                bytes_in, bytes_out = max(0, int(item.get("bytes_in", 0))), max(0, int(item.get("bytes_out", 0)))
                start, end = parse_datetime(str(item.get("period_start", ""))), parse_datetime(str(item.get("period_end", "")))
            except (TypeError, ValueError):
                continue
            if sub and start and end:
                UsageRecord.objects.create(subscription=sub, period_start=start, period_end=end, bytes_in=bytes_in,
                                           bytes_out=bytes_out, source="agent")
                touched.add(sub.pk)
                accepted += 1
        if touched:  # fair usage is checked as soon as fresh usage arrives, not only on the 15-minute run
            from apps.subscriptions.models import Subscription
            from apps.subscriptions.services import check_fair_usage

            for sub in Subscription.objects.filter(pk__in=touched, status="active", fup_applied=False).select_related("package__internet"):
                try:
                    check_fair_usage(sub)
                except Exception:  # noqa: BLE001 — retried by the scheduled check
                    pass
        return response.Response({"accepted": accepted, **conversation})


class HealthBoardView(views.APIView):
    """NOC → Network health: every site at a glance — agent, Starlink dishes, routers, customers online, problems.

    Each item gets a light: green (working), amber (working with a problem) or red (down / silent)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if not request.user.has_code("network.view"):
            raise PermissionDenied()
        from django.db.models import Count, Q

        from apps.core.models import SecurityAlert

        from .models import NetworkAlert, RouterCommand

        now = timezone.now()
        quiet = now - timezone.timedelta(minutes=5)

        def ago(t):
            return int((now - t).total_seconds()) if t else None

        cmd_counts = {r["router_id"]: r for r in RouterCommand.objects.filter(status__in=("queued", "sent", "failed"))
                      .values("router_id").annotate(pending=Count("id", filter=Q(status__in=("queued", "sent"))),
                                                    failed=Count("id", filter=Q(status="failed", updated_at__gte=now - timezone.timedelta(days=1))))}
        alerts = {}
        # Only alerts still going on: a resolved alert ("KTG down" from last week) must not sit under a working router.
        for a in (NetworkAlert.objects.filter(is_acknowledged=False, resolved_at__isnull=True)
                  .values("router_id", "terminal_id", "severity", "message")[:500]):
            alerts.setdefault(("r", a["router_id"]) if a["router_id"] else ("t", a["terminal_id"]), []).append(
                {"severity": a["severity"], "message": a["message"]})

        def router_row(r):
            snap = r.agent_snapshot or {}
            sessions = len(snap.get("ppp_active") or []) if r.management == "agent" else r.active_sessions
            c = cmd_counts.get(r.pk, {})
            light = {"online": "green", "degraded": "amber", "unknown": "grey"}.get(r.status, "red")  # grey = not reporting yet
            late = r.management == "agent" and RouterCommand.objects.filter(
                router=r, status__in=("queued", "sent"), created_at__lt=now - timezone.timedelta(minutes=10)).exists()
            if light == "green" and (c.get("failed") or late):
                light = "amber"  # online, but instructions are failing or not getting through
            seen = r.agent_reported_at if r.management == "agent" else r.last_seen_at
            quiet = STALE_NOTE if light in ("green", "amber") and quiet_text("router", seen, now) else ""
            if quiet:
                light = "amber"
            return {"id": r.pk, "name": r.name, "role": r.get_role_display(), "management": r.management,
                    "status": r.status, "light": light, "last_seen_seconds": ago(r.agent_reported_at if r.management == "agent" else r.last_seen_at),
                    "cpu": r.cpu_load, "memory": r.memory_used_percent, "customers_online": sessions,
                    "wifi_online": len(snap.get("hotspot_active") or []) if r.management == "agent" else None,
                    "pending_instructions": c.get("pending", 0), "failed_instructions": c.get("failed", 0),
                    "problem": "; ".join(x for x in (quiet, r.last_poll_error or "") if x), "alerts": alerts.get(("r", r.pk), [])}

        def dish_row(t):
            m = t.latest_metrics or {}
            light = {"online": "green", "degraded": "amber", "unknown": "grey"}.get(t.status, "red")
            quiet = STALE_NOTE if light in ("green", "amber") and quiet_text("starlink", t.last_seen_at, now) else ""
            if quiet:
                light = "amber"
            return {"id": t.pk, "name": t.name, "status": t.status, "light": light, "last_seen_seconds": ago(t.last_seen_at), "problem": quiet,
                    "latency_ms": m.get("latency_ms"), "packet_loss_percent": m.get("packet_loss_percent"),
                    "download_mbps": round(m["downlink_throughput_bps"] / 1e6, 1) if m.get("downlink_throughput_bps") else None,
                    "upload_mbps": round(m["uplink_throughput_bps"] / 1e6, 1) if m.get("uplink_throughput_bps") else None,
                    "obstruction_percent": m.get("obstruction_percent"), "simulated": bool(m.get("simulated")),
                    "alerts": alerts.get(("t", t.pk), [])}

        def agent_row(tok):
            hb = tok.last_heartbeat or {}
            silent = not tok.last_used_at or tok.last_used_at < quiet
            return {"id": tok.pk, "name": tok.name, "light": "red" if silent else "green", "last_seen_seconds": ago(tok.last_used_at),
                    "version": hb.get("version", ""), "host": hb.get("host", ""), "errors": hb.get("errors", [])}

        sites = []
        nodes = list(DistributionNode.objects.all().order_by("name")) + [None]
        for node in nodes:
            routers = [router_row(r) for r in Router.objects.filter(node=node, is_managed=True).order_by("name")]
            dishes = [dish_row(t) for t in StarlinkTerminal.objects.filter(node=node).order_by("name")]
            agents = [agent_row(t) for t in AgentToken.objects.filter(node=node, is_active=True)]
            if node is None and not (routers or dishes or agents):
                continue
            lights = [x["light"] for x in routers + dishes + agents]
            light = ("red" if "red" in lights else "amber" if "amber" in lights else "green" if "green" in lights else "grey")
            sites.append({"id": node.pk if node else None, "name": node.name if node else "Not assigned to a site",
                          "light": light, "agents": agents, "dishes": dishes, "routers": routers,
                          "customers_online": sum(r["customers_online"] or 0 for r in routers)})
        ops = SecurityAlert.objects.filter(kind="operations", acknowledged_at__isnull=True).order_by("-last_seen_at")
        return response.Response({
            "generated_at": now, "sites": sites,
            "totals": {"sites": len(sites), "red": sum(s["light"] == "red" for s in sites),
                       "amber": sum(s["light"] == "amber" for s in sites),
                       "routers_online": sum(1 for r in Router.objects.filter(is_managed=True, status="online")
                                             if not quiet_text("router", r.agent_reported_at if r.management == "agent" else r.last_seen_at, now)),
                       "routers": Router.objects.filter(is_managed=True).count(),
                       "dishes_online": sum(1 for t in StarlinkTerminal.objects.filter(status="online") if not quiet_text("starlink", t.last_seen_at, now)),
                       "dishes": StarlinkTerminal.objects.count()},
            "problems": [{"severity": a.severity, "title": a.title, "detail": a.detail, "since": a.created_at,
                          "count": a.count} for a in ops[:30]],
        })


# ------------------------------------------------------------------------------------------------ customer routers
from django.http import HttpResponse  # noqa: E402
from rest_framework import serializers as drf_serializers, viewsets  # noqa: E402

from . import cpe  # noqa: E402
from .models import CustomerRouter  # noqa: E402


class CustomerRouterSerializer(drf_serializers.ModelSerializer):
    online = drf_serializers.BooleanField(read_only=True)
    customer_name = drf_serializers.CharField(source="customer.display_name", read_only=True, default=None)
    account_number = drf_serializers.CharField(source="customer.account_number", read_only=True, default=None)
    plan = drf_serializers.CharField(source="subscription.package.name", read_only=True, default=None)
    plan_status = drf_serializers.CharField(source="subscription.status", read_only=True, default=None)
    work_order_number = drf_serializers.CharField(source="work_order.number", read_only=True, default=None)
    switched_by_name = drf_serializers.SerializerMethodField()
    has_setup_key = drf_serializers.SerializerMethodField()

    class Meta:
        model = CustomerRouter
        exclude = ["setup_key_hash", "device_token_hash"]

    def get_switched_by_name(self, obj):
        return (obj.switched_by.get_full_name() or obj.switched_by.email) if obj.switched_by_id else None

    def get_has_setup_key(self, obj):
        return bool(obj.setup_key_hash)


def _need(request, code, what):
    if not request.user.has_code(code):
        raise PermissionDenied(f"You don't have permission to {what}.")


def _text(body, status=200, name=None):
    resp = HttpResponse(body, status=status, content_type="text/plain; charset=utf-8")
    if name:
        resp["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp


class CustomerRouterViewSet(viewsets.ReadOnlyModelViewSet):
    """Every router installed at customers' homes: live status, and the controls (on/off, restart, setup)."""

    serializer_class = CustomerRouterSerializer
    permission_classes = [permissions.IsAuthenticated]
    filterset_fields = ["state", "admin_enabled", "customer"]
    search_fields = ["serial_number", "mac_address", "label", "customer__account_number", "customer__user__first_name",
                     "customer__user__last_name", "customer__company_name"]

    def get_queryset(self):
        _need(self.request, "network.view", "see customer routers")
        qs = CustomerRouter.objects.select_related("customer__user", "subscription__package", "work_order", "switched_by")
        status = self.request.query_params.get("status")
        recent = timezone.now() - timedelta(seconds=CustomerRouter.ONLINE_WITHIN)
        if status == "online":
            qs = qs.filter(state="active", last_seen_at__gte=recent)
        elif status == "offline":
            qs = qs.filter(state="active").exclude(last_seen_at__gte=recent)
        elif status == "off":
            qs = qs.filter(admin_enabled=False)
        return qs

    @decorators.action(detail=False, methods=["get"])
    def summary(self, request):
        _need(request, "network.view", "see customer routers")
        recent = timezone.now() - timedelta(seconds=CustomerRouter.ONLINE_WITHIN)
        qs = CustomerRouter.objects.all()
        active = qs.filter(state="active")
        return response.Response({
            "total": qs.exclude(state="retired").count(), "in_stock": qs.filter(state="in_stock").count(),
            "waiting_setup": qs.filter(state="assigned").count(),
            "online": active.filter(last_seen_at__gte=recent).count(),
            "offline": active.exclude(last_seen_at__gte=recent).count(),
            "switched_off": qs.filter(admin_enabled=False).exclude(state="retired").count(),
        })

    @decorators.action(detail=False, methods=["post"])
    def register(self, request):
        _need(request, "network.manage", "register routers")
        try:
            r = cpe.register(request.data.get("serial_number"), request.data.get("mac_address", ""),
                             request.data.get("model", ""), request.data.get("label", ""), by=request.user)
            key, script = cpe.issue_setup_key(r, by=request.user)
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})
        return response.Response({"router": CustomerRouterSerializer(r).data, "setup_key": key, "bootstrap": script}, status=201)

    @decorators.action(detail=True, methods=["post"], url_path="setup-key")
    def setup_key(self, request, pk=None):
        """A new one-time setup key + bootstrap script (shown once). Revokes the router's current setup."""
        _need(request, "network.manage", "issue setup keys")
        r = self.get_object()
        try:
            key, script = cpe.issue_setup_key(r, by=request.user)
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})
        return response.Response({"router": CustomerRouterSerializer(r).data, "setup_key": key, "bootstrap": script})

    @decorators.action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        from apps.customers.models import Customer

        _need(request, "network.manage", "assign routers")
        r = self.get_object()
        cust = Customer.objects.filter(account_number__iexact=str(request.data.get("account_number", "")).strip()).first()
        if cust is None:
            raise ValidationError({"account_number": "No customer with this account number."})
        try:
            cpe.assign(r, cust, request.user)
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})
        r.refresh_from_db()
        return response.Response(CustomerRouterSerializer(r).data)

    @decorators.action(detail=True, methods=["post"])
    def switch(self, request, pk=None):
        _need(request, "network.provision", "switch customer routers on or off")
        r = self.get_object()
        try:
            cpe.switch(r, bool(request.data.get("on")), request.user, request.data.get("reason", ""))
        except ValueError as exc:
            raise ValidationError({"reason": str(exc)})
        r.refresh_from_db()
        return response.Response(CustomerRouterSerializer(r).data)

    @decorators.action(detail=True, methods=["post"])
    def restart(self, request, pk=None):
        _need(request, "network.provision", "restart customer routers")
        r = self.get_object()
        if r.state != "active":
            raise ValidationError({"detail": "Only a router that's set up can be restarted."})
        cpe.request_restart(r, request.user)
        return response.Response({"detail": "The router will restart at its next check-in (within a minute, if it's online).",
                                  **CustomerRouterSerializer(r).data})

    @decorators.action(detail=True, methods=["post"])
    def retire(self, request, pk=None):
        _need(request, "network.manage", "retire routers")
        r = cpe.retire(self.get_object(), request.user)
        return response.Response(CustomerRouterSerializer(r).data)


class TechRouterInstallView(views.APIView):
    """A technician connects a registered router to the customer on their own open job (scans/types the serial)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from apps.customers.models import Customer

        r = CustomerRouter.objects.filter(serial_number__iexact=cpe.clean_serial(request.data.get("serial_number"))).first()
        if r is None:
            raise ValidationError({"serial_number": "This router isn't registered. Ask the store to register it first."})
        cust = Customer.objects.filter(account_number__iexact=str(request.data.get("account_number", "")).strip()).first()
        if cust is None:
            raise ValidationError({"account_number": "No customer with this account number."})
        allowed, wo = cpe.can_assign(request.user, cust)
        if not allowed:
            raise PermissionDenied("You can only install a router for a customer on one of your open jobs.")
        try:
            cpe.assign(r, cust, request.user, work_order=wo)
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})
        r.refresh_from_db()
        paid = cpe.plan_paid(r.subscription)
        return response.Response({
            "serial_number": r.serial_number, "customer": str(cust), "state": r.state, "paid": paid,
            "message": ("Connected. Plug the router's port 1 (ether1) into the NetPilot line: it sets itself up within a few "
                        "minutes." if paid else "Connected, but the customer hasn't paid yet: the router will set itself up "
                        "as soon as they pay."),
            "has_setup_key": bool(r.setup_key_hash) or r.state == "active",
        })


def _client_ip(request):
    from apps.core.middleware import client_ip

    return client_ip(request)


def _too_many(request, kind, limit):
    from django.core.cache import cache

    key = f"cpe-{kind}:{_client_ip(request)}"
    n = cache.get_or_set(key, 0, 3600)
    try:
        n = cache.incr(key)
    except ValueError:
        cache.set(key, 1, 3600)
        n = 1
    return n > limit


class CPESetupView(views.APIView):
    """A customer router asks for its settings. Plain-text RouterOS answers (the router imports them)."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        if _too_many(request, "setup", 30):
            return _text(':log warning "NetPilot: too many setup attempts, try later"\n', status=429)
        try:
            router, script = cpe.setup(request.data.get("serial"), request.data.get("mac"), request.data.get("key"),
                                       ip=_client_ip(request))
        except cpe.Refused as exc:
            if exc.alert:
                cpe._alert(*exc.alert)
            msg = str(exc).replace('"', "'")
            return _text(f':log warning "NetPilot: {msg}"\n', status=exc.status)
        return _text(script)


class CPECheckinView(views.APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        if _too_many(request, "checkin", 600):
            return _text("", status=429)
        try:
            _router, script = cpe.checkin(request.META.get("HTTP_X_NETPILOT_DEVICE", ""), request.data, ip=_client_ip(request))
        except cpe.Refused:
            return _text(':log warning "NetPilot: check-in refused"\n', status=403)
        return _text(script)


# ------------------------------------------------------------------------------------------------ self-healing
class SelfHealView(views.APIView):
    """What the network fixed by itself, what it's working on, and the on/off switch."""

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not request.user.is_authenticated or not request.user.has_code("network.view"):
            raise PermissionDenied()

    @staticmethod
    def _row(c):
        target = c.customer_router or c.access_point
        who = ""
        if c.customer_router_id:
            who = str(c.customer_router.customer or "")
        elif c.access_point_id and c.access_point.location_id:
            who = c.access_point.location.name
        return {"id": c.id, "kind": c.kind, "kind_label": c.get_kind_display(), "state": c.state,
                "state_label": c.get_state_display(), "target": str(target), "who": who,
                "customer_router": c.customer_router_id, "access_point": c.access_point_id,
                "attempts": c.attempts, "steps": c.steps, "customers_notified": len(c.customers_notified or []),
                "work_order": c.work_order.number if c.work_order_id else "",
                "work_order_id": c.work_order_id, "outcome": c.outcome, "created_at": c.created_at, "ended_at": c.ended_at}

    def get(self, request):
        from django.db.models import Count

        from apps.core.models import SystemSetting

        from . import self_heal
        from .models import SelfHealCase

        since = timezone.now() - timedelta(days=30)
        qs = SelfHealCase.objects.select_related("customer_router__customer", "access_point__location", "work_order")
        state = request.query_params.get("state")
        if state:
            qs = qs.filter(state=state)
        counts = dict(SelfHealCase.objects.filter(created_at__gte=since).values_list("state").annotate(n=Count("id")))
        return response.Response({
            "enabled": self_heal.enabled(),
            "job_after_minutes": int(SystemSetting.get("selfheal.job_after_minutes", 60) or 60),
            "last_30_days": {"fixed": counts.get("fixed", 0), "escalated": counts.get("escalated", 0) + counts.get("resolved", 0),
                             "working": SelfHealCase.objects.filter(state="working").count(),
                             "stopped": counts.get("stopped", 0)},
            "results": [self._row(c) for c in qs[:200]],
        })

    def post(self, request):
        from apps.core.models import SystemSetting

        if not request.user.has_code("network.manage"):
            raise PermissionDenied()
        changed = {}
        if "enabled" in request.data:
            on = request.data.get("enabled") in (True, "true", "1", 1, "on")
            SystemSetting.objects.update_or_create(key="selfheal.enabled", defaults={"value": on, "category": "network"})
            changed["enabled"] = on
        if "job_after_minutes" in request.data:
            mins = max(15, min(1440, to_int(request.data.get("job_after_minutes"), 60)))
            SystemSetting.objects.update_or_create(key="selfheal.job_after_minutes", defaults={"value": mins, "category": "network"})
            changed["job_after_minutes"] = mins
        audit("network.self_heal_settings", category="network", metadata=changed)
        return self.get(request)


# ----------------------------------------------------------------------------------------------- RADIUS server
class RadiusServerView(views.APIView):
    """NetPilot → Devices → RADIUS server: status, one-time setup command, test, go live, router tunnel keys."""

    def _owner(self, request):
        return request_is_owner(request.user)

    def get(self, request, action=None):
        if not request.user.has_code("network.view"):
            raise PermissionDenied("This isn't part of your role.")
        from . import radius_server

        return response.Response(radius_server.status(owner=self._owner(request)))

    def post(self, request, action=None):
        from . import radius_server

        if action == "router-key":
            if not request.user.has_code("network.manage"):
                raise PermissionDenied("This isn't part of your role.")
            router = Router.objects.filter(pk=request.data.get("router")).first()
            if not router:
                raise ValidationError({"router": "Pick a router."})
            key = str(request.data.get("public_key", "")).strip()
            if key and not radius_server.valid_wg_key(key):
                raise ValidationError({"public_key": "That isn't a WireGuard public key (44 characters ending in =). Copy it from /interface wireguard print."})
            router.wg_public_key = key
            router.save(update_fields=["wg_public_key", "updated_at"])
            audit("network.router_tunnel_key", category="network", target=router)
            return response.Response({"detail": f"Saved. The RADIUS server lets {router.name} into the tunnel within a minute." if key else "Removed."})
        if not self._owner(request):
            raise PermissionDenied("Only the owner can change the RADIUS server.")
        try:
            if action == "enrolment":
                return response.Response(radius_server.new_enrolment(request.user))
            if action == "test":
                r = radius_server.test(request.user)
                return response.Response({**r, "detail": f"Working — NetPilot wrote and removed a test login ({r['logins']} logins stored)."})
            if action in ("live", "demo"):
                mode = radius_server.set_mode(action, request.user)
                return response.Response({"mode": mode, "detail": "RADIUS is live: logins now go to your RADIUS server." if mode == "live"
                                          else "RADIUS is back in demo mode."})
        except RuntimeError as exc:
            raise ValidationError({"detail": str(exc)})
        raise ValidationError({"detail": "Unknown action."})


class RadiusServerPublicView(views.APIView):
    """Used by the RADIUS server itself: the installer script, one-time registration, and the every-minute sync."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request, action=None):
        scripts = {"install.sh": "radius_install.sh", "watchdog.sh": "watchdog_install.sh"}
        if action not in scripts:
            return response.Response(status=404)
        from pathlib import Path

        from django.http import HttpResponse

        script = (Path(__file__).parent / "scripts" / scripts[action]).read_text()
        return HttpResponse(script, content_type="text/x-shellscript; charset=utf-8")

    def post(self, request, action=None):
        from . import radius_server

        if action == "enroll":
            from apps.core.middleware import client_ip

            try:
                token = radius_server.enrol(str(request.data.get("code", "")), request.data, client_ip(request) or "")
            except PermissionError as exc:
                return response.Response({"detail": str(exc)}, status=403)
            except ValueError as exc:
                return response.Response({"detail": f"The server sent incomplete details ({exc})."}, status=400)
            return response.Response({"token": token, "detail": "Registered."}, status=201)
        if action == "sync":
            row = radius_server.check_token(request.META.get("HTTP_AUTHORIZATION", ""))
            if not row:
                return response.Response({"detail": "Unknown RADIUS server."}, status=401)
            radius_server.heartbeat(row, request.data if isinstance(request.data, dict) else {})
            return response.Response({"peers": radius_server.peers()})
        return response.Response(status=404)


class NetworkCareView(views.APIView):
    """/network/care/<tool>/ — planned maintenance calendar and PPPoE reconnect health (read-only)."""

    def get(self, request, tool):
        if not request.user.is_authenticated or not request.user.has_code("network.view"):
            raise PermissionDenied("This isn't part of your role.")
        from . import care

        if tool == "calendar":
            return response.Response(care.calendar(max(7, min(to_int(request.query_params.get("days"), 60), 365))))
        if tool == "reconnects":
            return response.Response(care.reconnect_health(max(1, min(to_int(request.query_params.get("days"), 7), 30))))
        raise ValidationError("Unknown tool.")


class RouterChoicesView(views.APIView):
    """Router names for filters and pickers, readable by any staff member (no addresses, passwords or settings)."""

    def get(self, request):
        from apps.accounts.rbac import STAFF_ROLES

        if not (request.user.is_authenticated and (request.user.role in STAFF_ROLES or request.user.is_superuser)):
            raise PermissionDenied("This isn't part of your role.")
        rows = [{"id": r.id, "name": r.name, "role": r.role, "status": r.status, "sample": r.is_demo}
                for r in Router.objects.order_by("is_demo", "name").only("id", "name", "role", "status", "is_demo")]
        return response.Response({"count": len(rows), "results": rows})


class CustomerSpeedCheckView(views.APIView):
    """Live speed, the router's speed limit and line quality for one home customer, read from their MikroTik."""

    def get(self, request):
        from apps.customers.models import Customer
        from apps.ops.views import need

        from . import speedcheck

        need(request.user, "network.view", "customers.view", "support.view")
        cust = Customer.objects.filter(pk=to_int(request.query_params.get("customer"), 0)).first()
        if not cust:
            raise ValidationError({"customer": "Choose a customer."})
        part = request.query_params.get("part")
        if part == "live":  # the moving needle: only the current speed, several times a second
            return response.Response(speedcheck.live_rate(cust))
        if part == "tests":  # the customer's own speed tests, to show a new one as soon as they finish it
            return response.Response({"device_tests": speedcheck.device_tests(cust)})
        return response.Response(speedcheck.customer_speed(cust, ping=request.query_params.get("ping", "1") != "0"))


class LoadBalanceView(views.APIView):
    """Use two or more internet links on one router: read its ports, turn it on (share or backup), keep, check, turn off."""

    ACTIONS = {"on", "keep", "off", "check", "port-setup", "port-status", "port-keep", "port-restore"}

    def get(self, request, pk):
        _need(request, "network.view", "see load balancing")
        from . import loadbalance

        from apps.ops.services import is_owner

        data = loadbalance.overview(get_object_or_404(Router, pk=pk))
        data["can_change"] = is_owner(request.user)
        return response.Response(data)

    def post(self, request, pk, action):
        from . import loadbalance

        if action not in self.ACTIONS:
            raise ValidationError("Unknown action.")
        router = get_object_or_404(Router, pk=pk)
        if action == "port-status":
            _need(request, "network.view", "check the port")
            try:
                return response.Response(loadbalance.port_status(router))
            except IntegrationError as exc:
                raise ValidationError(f"The router didn't answer: {exc}") from exc
        if action == "check":
            _need(request, "network.view", "check the links")
            from apps.ops.services import is_owner

            return response.Response({**loadbalance.overview(router, fresh=True), "can_change": is_owner(request.user)})
        from apps.ops.services import is_owner

        if not is_owner(request.user):  # it changes how every customer reaches the internet
            raise PermissionDenied("Only the owner or a super admin can change load balancing.")
        try:
            if action == "on":
                d = request.data
                return response.Response(loadbalance.turn_on(router, request.user, str(d.get("mode") or ""),
                                                             d.get("links") or [], str(d.get("main_port") or "")))
            if action == "keep":
                return response.Response(loadbalance.keep(router, request.user))
            if action == "port-setup":
                return response.Response(loadbalance.port_setup(router, request.user, request.data.get("port")))
            if action == "port-keep":
                return response.Response(loadbalance.port_keep(router, request.user))
            if action == "port-restore":
                return response.Response(loadbalance.port_restore(router, request.user))
            return response.Response(loadbalance.turn_off(router, request.user))
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        except IntegrationError as exc:
            raise ValidationError(f"The router didn't accept it: {exc}") from exc
