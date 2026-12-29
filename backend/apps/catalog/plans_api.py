"""Packages & plans (admin): hotspot, PPPoE and static IP plans, bandwidth plans, advanced bandwidth (shared pools),
quality of service, hotspot trials, plans under FUP, TV plans, social media bundles.

Every change is recorded in the audit log. Speed changes are pushed to routers (router-API venues); RADIUS venues
read the new speed at each login, and Wi-Fi codes already sold pick it up through the 3-minute reconcile.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit
from apps.core.models import SystemSetting

from .models import BandwidthProfile, InternetPackage, Product, SharedPool

KINDS = {"hotspot": "Hotspot", "pppoe": "PPPoE", "static": "Static IP"}
APPS = ["whatsapp", "facebook", "instagram", "tiktok", "youtube", "x", "telegram", "snapchat", "netflix"]
OWNER_ROLES = ("super_admin", "isp_owner")


# --------------------------------------------------------------------------------------------- input helpers
def _dec(v, field, lo=Decimal("0"), hi=Decimal("100000"), blank=None):
    if v in (None, ""):
        return blank
    try:
        n = Decimal(str(v).strip())
    except Exception:  # noqa: BLE001
        raise ValidationError({field: "Enter a number."})
    if not n.is_finite() or n < lo or n > hi:
        raise ValidationError({field: f"Must be between {lo} and {hi}."})
    return n


def _int(v, field, lo=0, hi=10 ** 9, blank=None):
    if v in (None, ""):
        return blank
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        raise ValidationError({field: "Enter a whole number."})
    if n < lo or n > hi:
        raise ValidationError({field: f"Must be between {lo} and {hi}."})
    return n


def _bool(v):
    return v is True or str(v).strip().lower() in ("1", "true", "yes", "on")


def _text(v, n):
    return str(v or "").strip()[:n]


def settings_get():
    s = SystemSetting.get("plans.qos", {}) or {}
    return {"priority_tiers": s.get("priority_tiers", True) is not False, "tv_hide_main": bool(s.get("tv_hide_main", False))}


def _kind_of(p):
    i = getattr(p, "internet", None)
    if p.category == "hotspot":
        return "hotspot"
    return i.service_type if i else "pppoe"


class _Base(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def can_view(self, kind=None):
        u = self.request.user
        codes = ("hotspot.view",) if kind == "hotspot" else ("catalog.view", "hotspot.view") if kind is None else ("catalog.view",)
        if not any(u.has_code(c) for c in codes):
            raise PermissionDenied("Packages and plans aren't part of your role.")

    def need_manage(self, kind=None):
        code = "hotspot.manage" if kind == "hotspot" else "catalog.manage"
        if not self.request.user.has_code(code):
            raise PermissionDenied("You can see plans but not change them.")

    def need_owner(self):
        if getattr(self.request.user, "role", "") not in OWNER_ROLES:
            raise PermissionDenied("Only the owner or a super admin can change this.")


# What a customer gets for their money. Changing any of these (or making a new plan) is the owner's decision — a lower
# price, longer time, faster speed or bigger cap is internet nobody paid for. Staff can still rename, show/hide, sync.
VALUE_FIELDS_P = ("price", "duration_minutes", "happy_price", "happy_from", "happy_until", "happy_days")
VALUE_FIELDS_I = ("download_mbps", "upload_mbps", "data_cap_mb", "max_devices", "time_limit_minutes", "limit_type",
                  "bandwidth_profile_id", "shared_users")


def _norm(v):
    """Blank, 0 and None mean the same; 500 and 500.00 are the same price."""
    if v in (None, "", 0):
        return None
    try:
        return Decimal(str(v)).normalize()
    except Exception:  # noqa: BLE001
        return str(v)


def _value_snapshot(p, i):
    pv = {f: _norm(getattr(p, f, None)) for f in VALUE_FIELDS_P if f != "duration_minutes"}
    pv["duration_minutes"] = _norm(p.service_minutes)  # a plan's length, however it was set
    return (pv, {f: _norm(getattr(i, f, None)) for f in VALUE_FIELDS_I})


def _value_changed(before, p, i):
    after = _value_snapshot(p, i)
    return [f for f, v in {**before[0], **before[1]}.items() if v != {**after[0], **after[1]}.get(f)]


def _qs(kind):
    qs = Product.objects.select_related("internet", "internet__bandwidth_profile", "internet__shared_pool", "internet__fup_profile",
                                        "internet__router")
    if kind == "hotspot":
        return qs.filter(category="hotspot")
    return qs.filter(category="internet", internet__service_type=kind)


def _time_or_none(v, field):
    from datetime import time

    if not v:
        return None
    try:
        hh, mm = str(v)[:5].split(":")
        return time(int(hh), int(mm))
    except Exception:  # noqa: BLE001
        raise ValidationError({field: "Use a time like 14:00."})


def plan_row(p, sold=None):
    i = getattr(p, "internet", None)
    kind = _kind_of(p)
    row = {"id": p.id, "code": p.code, "name": p.name, "kind": kind, "price": str(p.price), "minutes": p.service_minutes,
           "is_active": p.is_active, "self_purchase": p.self_purchase, "is_featured": p.is_featured,
           "popular_label": p.popular_label, "tv_combo": p.tv_combo, "device_pass": p.device_pass, "sort_order": p.sort_order,
           "visible_from": p.visible_from, "visible_until": p.visible_until, "visible_days": p.visible_days,
           "happy_price": str(p.happy_price) if p.happy_price is not None else None, "happy_from": p.happy_from,
           "happy_until": p.happy_until, "happy_days": p.happy_days}
    if i:
        row.update({"download_mbps": float(i.download_mbps), "upload_mbps": float(i.upload_mbps),
                    "data_cap_mb": i.data_cap_mb, "devices": i.max_devices or 1, "priority": i.priority,
                    "rate_limit": i.rate_limit(), "profile": i.profile_name,
                    "bandwidth_profile": i.bandwidth_profile_id, "bandwidth_profile_name": i.bandwidth_profile.name if i.bandwidth_profile_id else "",
                    "shared_pool": i.shared_pool_id, "shared_pool_name": i.shared_pool.name if i.shared_pool_id else "",
                    "active_pool": i.active_pool, "expired_pool": i.expired_pool, "static_ip_range": i.static_ip_range,
                    "allowed_apps": i.allowed_apps, "social_apps": i.social_apps,
                    "fup_profile": i.fup_profile_id, "fup_profile_name": i.fup_profile.name if i.fup_profile_id else "",
                    "router": i.router_id, "router_name": i.router.name if i.router_id else "", "radius_plan": i.radius_plan,
                    "limit_type": i.limit_type or ("data" if i.data_cap_mb else ""), "time_limit_minutes": i.time_limit_minutes,
                    "plan_type": "Limited" if (i.limit_type or i.data_cap_mb) else "Unlimited"})
    if kind == "hotspot":
        row["locations"] = [{"id": l.id, "name": l.name, "router": l.router.name if l.router_id else ""}
                            for l in p.hotspotlocation_set.select_related("router").all()]
    if sold is not None:
        row["in_use"] = sold
    return row


def _apply_fields(p, i, d, kind):
    """Copy the posted fields onto the product (p) and its internet profile (i). Returns True if the speed changed."""
    before = i.rate_limit() if i.pk else None
    if "name" in d:
        p.name = _text(d["name"], 120)
    if "price" in d:
        p.price = _dec(d["price"], "price", Decimal("0.01"), Decimal("1000000"), blank=p.price)
    if "minutes" in d:
        p.duration_minutes = _int(d["minutes"], "minutes", 1, 60 * 24 * 400, blank=p.duration_minutes)
    for f in ("is_active", "self_purchase", "is_featured", "tv_combo"):
        if f in d:
            setattr(p, f, _bool(d[f]))
    if "popular_label" in d:
        p.popular_label = _text(d["popular_label"], 30)
    if "happy_price" in d:  # happy hour: owner-set lower price for new Wi-Fi purchases inside the window
        hp = d.get("happy_price")
        p.happy_price = _dec(hp, "happy_price", Decimal("1"), Decimal("1000000")) if hp not in (None, "", 0, "0") else None
        p.happy_from = _time_or_none(d.get("happy_from"), "happy_from")
        p.happy_until = _time_or_none(d.get("happy_until"), "happy_until")
        p.happy_days = "".join(sorted({c for c in str(d.get("happy_days") or "") if c in "0123456"}))
    if p.happy_price is not None:
        if kind != "hotspot":
            raise ValidationError({"happy_price": "Happy hour is for Wi-Fi (hotspot) plans."})
        if p.happy_price >= p.price:
            raise ValidationError({"happy_price": "The happy-hour price must be lower than the normal price."})
        if not (p.happy_from and p.happy_until) or p.happy_from == p.happy_until:
            raise ValidationError({"happy_from": "Set when happy hour starts and ends (e.g. 14:00 to 17:00)."})
    if p.tv_combo and kind != "hotspot":
        raise ValidationError({"tv_combo": "TV + phone combo is for hotspot packages."})
    for f in ("download_mbps", "upload_mbps"):
        if f in d:
            setattr(i, f, _dec(d[f], f, Decimal("0.1"), Decimal("10000"), blank=getattr(i, f)))
    if "data_cap_mb" in d:
        i.data_cap_mb = _int(d["data_cap_mb"], "data_cap_mb", 0, 10_000_000) or None
    if "devices" in d:
        i.max_devices = _int(d["devices"], "devices", 1, 50, blank=1)
    if "priority" in d:
        i.priority = _int(d["priority"], "priority", 1, 8, blank=8)
    for f, n in (("active_pool", 64), ("expired_pool", 64), ("static_ip_range", 64)):
        if f in d:
            v = _text(d[f], n)
            if v and not all(c.isalnum() or c in "-_." for c in v):
                raise ValidationError({f: "Use the pool's name as it is on the router (letters, numbers, - _ .)."})
            setattr(i, f, v)
    if "radius_plan" in d:
        i.radius_plan = _bool(d["radius_plan"])
    if "limit_type" in d:
        lt = str(d.get("limit_type") or "")
        if lt not in ("", "time", "data", "both"):
            raise ValidationError({"limit_type": "Choose Time limit, Data limit or Both."})
        i.limit_type = lt
        if lt not in ("time", "both"):
            i.time_limit_minutes = None
        if lt not in ("data", "both"):
            i.data_cap_mb = None
    if "time_limit_minutes" in d and i.limit_type in ("time", "both"):
        i.time_limit_minutes = _int(d["time_limit_minutes"], "time_limit_minutes", 1, 60 * 24 * 400)
    if i.limit_type in ("time", "both") and not i.time_limit_minutes:
        raise ValidationError({"time_limit": "Enter the time limit."})
    if i.limit_type in ("data", "both") and not i.data_cap_mb:
        raise ValidationError({"data_limit": "Enter the data limit."})
    if "router" in d:
        from apps.network.models import Router

        i.router = Router.objects.filter(pk=d["router"]).first() if d["router"] else None
        if d["router"] and not i.router:
            raise ValidationError({"router": "Choose a router."})
    if "bandwidth_profile" in d:
        i.bandwidth_profile = BandwidthProfile.objects.filter(pk=d["bandwidth_profile"]).first() if d["bandwidth_profile"] else None
    if "shared_pool" in d:
        i.shared_pool = SharedPool.objects.filter(pk=d["shared_pool"]).first() if d["shared_pool"] else None
    if i.bandwidth_profile_id:
        i.bandwidth_profile.apply_to(i)
    if kind == "static" and not i.static_ip_range:
        raise ValidationError({"static_ip_range": "Choose the IP pool static customers get their addresses from."})
    if not p.name or p.price is None or p.price <= 0 or p.service_minutes <= 0:
        raise ValidationError("Give the plan a name, a price above zero and a validity.")
    if not i.download_mbps or not i.upload_mbps:
        raise ValidationError("Set the speed, or choose a bandwidth plan.")
    return before != i.rate_limit()


def _venues_for_router(p, i):
    """Hotspot plans live on a router: they are sold at that router's hotspot venue(s)."""
    from apps.hotspot.models import HotspotLocation

    if not i.router_id:
        return
    locs = list(HotspotLocation.objects.filter(router_id=i.router_id))
    if not locs:
        raise ValidationError({"router": f"{i.router.name} has no hotspot venue yet. Add one in Hotspot → Locations first."})
    p.hotspotlocation_set.set(locs)


def _all_venues(p):
    from apps.hotspot.models import HotspotLocation

    p.hotspotlocation_set.set(HotspotLocation.objects.all())


def push_plan(p, router=None):
    """Put the plan's speed profile on the routers that use it. Returns {routers_updated, routers_failed}."""
    from apps.network import mikrotik
    from apps.network.models import Router

    i = p.internet
    done, failed = 0, []
    if router is None and i.router_id:
        router = i.router
    elif router is not None and i.router_id and i.router_id != router.pk:
        return {"routers_updated": 0, "routers_failed": []}  # this plan isn't on that router
    if _kind_of(p) == "hotspot":
        locs = p.hotspotlocation_set.select_related("router").filter(router__isnull=False)
        if router:
            locs = locs.filter(router=router)
        targets = [(l.router, "hotspot") for l in locs if l.router.provisioning_method != "radius"]
    else:
        rs = Router.objects.filter(is_managed=True).exclude(provisioning_method="radius")
        rs = rs.filter(pk=router.pk) if router else rs.filter(
            Q(pppoeaccount__subscription__package=p) | Q(role__in=("core", "distribution"))).distinct()
        targets = [(r, "ppp") for r in rs]
    for r, how in targets:
        try:
            if how == "hotspot":
                mikrotik.call(r, "ensure_hotspot_profile", i.profile_name, i.rate_limit(), i.max_devices or 1)
            else:
                mikrotik.call(r, "ensure_ppp_profile", i.profile_name, i.rate_limit(), None, i.active_pool or None)
            done += 1
        except Exception:  # noqa: BLE001 — offline router: reported, retried on the next sync
            failed.append(r.name)
    return {"routers_updated": done, "routers_failed": failed}


# ------------------------------------------------------------------------------------------------- plans
class PlansView(_Base):
    """GET /catalog/plans/?kind=hotspot|pppoe|static, POST to create."""

    def get(self, request):
        kind = request.query_params.get("kind", "hotspot")
        if kind not in KINDS:
            raise ValidationError({"kind": "Unknown plan type."})
        self.can_view(kind)
        since = timezone.now() - timedelta(days=30)
        qs = _qs(kind).prefetch_related("hotspotlocation_set__router")
        if kind == "hotspot":
            qs = qs.annotate(_n=Count("hotspotpurchase", filter=Q(hotspotpurchase__status="paid", hotspotpurchase__created_at__gte=since)))
        else:
            qs = qs.annotate(_n=Count("subscriptions", filter=Q(subscriptions__status__in=("active", "grace", "suspended"))))
        rows = [plan_row(p, p._n) for p in qs.order_by("sort_order", "price", "id")]
        return response.Response({"results": rows, "kind": kind, "settings": settings_get(),
                                  "bandwidth_profiles": list(BandwidthProfile.objects.values("id", "name", "download_mbps", "upload_mbps")),
                                  "shared_pools": list(SharedPool.objects.filter(is_active=True).values("id", "name"))})

    @transaction.atomic
    def post(self, request):
        d = request.data
        kind = d.get("kind", "hotspot")
        if kind not in KINDS:
            raise ValidationError({"kind": "Unknown plan type."})
        self.need_manage(kind)
        self.need_owner()  # a new plan sets a price and what it buys
        name = _text(d.get("name"), 120)
        code = slugify(f"{'wifi' if kind == 'hotspot' else kind}-{name}")[:40] or f"plan-{timezone.now():%H%M%S}"
        if Product.objects.filter(code=code).exists():
            code = f"{code[:33]}-{timezone.now():%H%M%S}"
        p = Product(code=code, name=name, category="hotspot" if kind == "hotspot" else "internet", audience="all",
                    price=Decimal("0"), billing_period="hour" if kind == "hotspot" else "month", is_active=True,
                    description=_text(d.get("description"), 500) or f"{name}.")
        i = InternetPackage(service_type=kind, download_mbps=Decimal("0"), upload_mbps=Decimal("0"))
        if kind == "hotspot":
            i.max_devices = 1
        _apply_fields(p, i, {"minutes": 60 if kind == "hotspot" else 43200, **d}, kind)
        last = _qs(kind).order_by("-sort_order").values_list("sort_order", flat=True).first()
        p.sort_order = min(32000, (last or 0) + 10)
        p.save()
        i.product = p
        i.save()
        if kind == "hotspot" and "locations" in d:
            from apps.hotspot.models import HotspotLocation

            for loc in HotspotLocation.objects.filter(pk__in=d.get("locations") or []):
                loc.packages.add(p)
        if kind == "hotspot" and d.get("router"):
            _venues_for_router(p, i)
        elif kind == "hotspot" and not d.get("locations"):
            _all_venues(p)  # no router chosen = "All": on sale at every hotspot venue
        audit("catalog.plan_created", category="catalog", target=p, metadata={"kind": kind, "price": str(p.price)})
        p = _qs(kind).get(pk=p.pk)
        return response.Response({**plan_row(p, 0), "pushed": push_plan(p)}, status=201)


class PlanDetailView(_Base):
    def _get(self, pk):
        p = get_object_or_404(Product.objects.select_related("internet"), pk=pk, category__in=("hotspot", "internet"))
        if not hasattr(p, "internet"):
            raise ValidationError("This product has no internet profile.")
        return p, _kind_of(p)

    @transaction.atomic
    def patch(self, request, pk):
        p, kind = self._get(pk)
        self.need_manage(kind)
        i = p.internet
        before = _value_snapshot(p, i)
        changed = _apply_fields(p, i, request.data, kind)
        moved = _value_changed(before, p, i)
        if moved and getattr(request.user, "role", "") not in OWNER_ROLES:
            raise PermissionDenied("Only the owner can change a plan's price, time, speed, data or devices "
                                   f"({', '.join(moved)}). You can still rename it or show/hide it.")
        p.save()
        i.save()
        if kind == "hotspot" and "locations" in request.data:
            from apps.hotspot.models import HotspotLocation

            p.hotspotlocation_set.set(HotspotLocation.objects.filter(pk__in=request.data.get("locations") or []))
        if kind == "hotspot" and request.data.get("router"):
            _venues_for_router(p, i)
        elif kind == "hotspot" and "router" in request.data and "locations" not in request.data:
            _all_venues(p)  # router cleared = "All"
        audit("catalog.plan_updated", category="catalog", target=p, changes={k: v for k, v in request.data.items() if k != "locations"})
        pushed = push_plan(p) if changed or "locations" in request.data or "router" in request.data else None
        return response.Response({**plan_row(_qs(kind).get(pk=p.pk)), "pushed": pushed})

    @transaction.atomic
    def post(self, request, pk, action):
        p, kind = self._get(pk)
        self.need_manage(kind)
        if action == "copy":
            i = p.internet
            src_locs = list(p.hotspotlocation_set.all()) if kind == "hotspot" else []
            import uuid

            p.pk, p.id = None, None
            if hasattr(p, "public_id"):
                p.public_id = uuid.uuid4()
            p.code = f"{p.code[:30]}-copy-{timezone.now():%H%M%S}"
            p.name = f"{p.name} (copy)"[:120]
            p.is_active = False  # a copy starts hidden: check it, then switch it on
            p.sort_order = min(32000, p.sort_order + 1)
            p.save()
            i.pk, i.id, i.product = None, None, p
            if hasattr(i, "public_id"):
                i.public_id = uuid.uuid4()
            i.mikrotik_profile = ""
            i.save()
            targets = request.data.get("locations")
            if kind == "hotspot":
                from apps.hotspot.models import HotspotLocation

                for loc in (HotspotLocation.objects.filter(pk__in=targets) if targets else src_locs):
                    loc.packages.add(p)
            audit("catalog.plan_copied", category="catalog", target=p)
            return response.Response(plan_row(_qs(kind).get(pk=p.pk)), status=201)
        if action == "sync":
            from apps.network.models import Router

            router = get_object_or_404(Router, pk=request.data["router"]) if request.data.get("router") else None
            return response.Response(push_plan(p, router))
        raise ValidationError("Unknown action.")


def _clone(p, router):
    import uuid

    i = p.internet
    p.pk, p.id, p.public_id = None, None, uuid.uuid4()
    p.code = f"{p.code[:28]}-{slugify(router.name)[:6]}-{timezone.now():%M%S%f}"[:60]
    p.save()
    i.pk, i.id, i.product, i.public_id, i.router, i.mikrotik_profile = None, None, p, uuid.uuid4(), router, ""
    i.save()
    if p.category == "hotspot":
        from apps.hotspot.models import HotspotLocation

        p.hotspotlocation_set.set(HotspotLocation.objects.filter(router=router))
    return p


@transaction.atomic
def copy_between_routers(kind, source, target):
    """Copy every enabled plan of this type from one router to another. Names already on the target are skipped."""
    from apps.network.models import Router

    src = get_object_or_404(Router, pk=source) if source else None
    dst = get_object_or_404(Router, pk=target) if target else None
    if not src or not dst or src.pk == dst.pk:
        raise ValidationError("Choose two different routers: where to copy from and where to copy to.")
    if kind == "hotspot":
        from apps.hotspot.models import HotspotLocation

        if not HotspotLocation.objects.filter(router=dst).exists():
            raise ValidationError(f"{dst.name} has no hotspot venue yet. Add one in Hotspot → Locations first.")
        plans = _qs(kind).filter(is_active=True).filter(Q(internet__router=src) | Q(hotspotlocation__router=src)).distinct()
    else:
        plans = _qs(kind).filter(is_active=True, internet__router=src)
    existing = {n.lower() for n in _qs(kind).filter(Q(internet__router=dst) | (Q(hotspotlocation__router=dst) if kind == "hotspot" else Q(pk=None)))
                .values_list("name", flat=True)}
    copied, skipped = [], []
    for p in list(plans):
        if p.name.lower() in existing:
            skipped.append(p.name)
            continue
        c = _clone(Product.objects.select_related("internet").get(pk=p.pk), dst)
        copied.append(c.name)
        push_plan(c)
    audit("catalog.plans_copied_between_routers", category="catalog",
          metadata={"kind": kind, "from": src.name, "to": dst.name, "copied": copied, "skipped": skipped})
    return {"copied": copied, "skipped": skipped}


class PlansBulkView(_Base):
    """POST /catalog/plans/bulk/<action>/ — delete, reorder, sync (all or one router)."""

    @transaction.atomic
    def post(self, request, action):
        kind = request.data.get("kind", "hotspot")
        if kind not in KINDS:
            raise ValidationError({"kind": "Unknown plan type."})
        self.need_manage(kind)
        ids = [int(x) for x in (request.data.get("ids") or []) if str(x).isdigit()]
        qs = _qs(kind)
        if action == "reorder":
            for n, pid in enumerate(ids):
                qs.filter(pk=pid).update(sort_order=(n + 1) * 10)
            audit("catalog.plans_reordered", category="catalog", metadata={"kind": kind, "order": ids})
            return response.Response({"ok": True})
        if action == "delete":
            from django.db.models import ProtectedError

            deleted, hidden = [], []
            for p in qs.filter(pk__in=ids):
                name = p.name
                try:
                    with transaction.atomic():
                        p.delete()
                    deleted.append(name)
                except ProtectedError:
                    # It has sales or customers: keep the records, take it off sale.
                    Product.objects.filter(pk=p.pk).update(is_active=False)
                    hidden.append(name)
            audit("catalog.plans_deleted", category="catalog", metadata={"kind": kind, "deleted": deleted, "hidden": hidden})
            return response.Response({"deleted": deleted, "hidden": hidden})
        if action == "copy":
            return response.Response(copy_between_routers(kind, request.data.get("source"), request.data.get("target")))
        if action == "sync":
            from apps.network.models import Router

            router = get_object_or_404(Router, pk=request.data["router"]) if request.data.get("router") else None
            plans = qs.filter(pk__in=ids) if ids else qs.filter(is_active=True)
            done, failed = 0, set()
            for p in plans:
                r = push_plan(p, router)
                done += r["routers_updated"]
                failed |= set(r["routers_failed"])
            audit("catalog.plans_synced", category="catalog", metadata={"kind": kind, "router": getattr(router, "name", "all")})
            return response.Response({"plans": plans.count(), "routers_updated": done, "routers_failed": sorted(failed)})
        raise ValidationError("Unknown action.")


# ------------------------------------------------------------------------------------- bandwidth plans
def _profile_row(b):
    return {"id": b.id, "name": b.name, "download_mbps": float(b.download_mbps), "upload_mbps": float(b.upload_mbps),
            "burst": b.burst, "burst_download_mbps": float(b.burst_download_mbps or 0) or None,
            "burst_upload_mbps": float(b.burst_upload_mbps or 0) or None,
            "threshold_download_mbps": float(b.threshold_download_mbps or 0) or None,
            "threshold_upload_mbps": float(b.threshold_upload_mbps or 0) or None, "burst_seconds": b.burst_seconds,
            "priority": b.priority,
            "used_by": [{"id": i.product_id, "name": i.product.name} for i in b.packages.select_related("product")]}


class BandwidthView(_Base):
    def get(self, request):
        self.can_view()
        return response.Response({"results": [_profile_row(b) for b in BandwidthProfile.objects.all()]})

    @transaction.atomic
    def post(self, request, pk=None):
        self.need_manage()
        b = get_object_or_404(BandwidthProfile, pk=pk) if pk else BandwidthProfile()
        d = request.data
        b.name = _text(d.get("name", b.name), 60)
        if not b.name:
            raise ValidationError({"name": "Give the bandwidth plan a name."})
        if BandwidthProfile.objects.filter(name__iexact=b.name).exclude(pk=b.pk).exists():
            raise ValidationError({"name": "Another bandwidth plan has this name."})
        b.download_mbps = _dec(d.get("download_mbps"), "download_mbps", Decimal("0.1"), Decimal("10000"), blank=b.download_mbps)
        b.upload_mbps = _dec(d.get("upload_mbps"), "upload_mbps", Decimal("0.1"), Decimal("10000"), blank=b.upload_mbps)
        if not b.download_mbps or not b.upload_mbps:
            raise ValidationError("Enter the download and upload speed.")
        b.burst = _bool(d.get("burst", b.burst))
        for f in ("burst_download_mbps", "burst_upload_mbps", "threshold_download_mbps", "threshold_upload_mbps"):
            setattr(b, f, _dec(d.get(f), f, Decimal("0.1"), Decimal("10000")) if b.burst else None)
        b.burst_seconds = _int(d.get("burst_seconds"), "burst_seconds", 1, 3600) if b.burst else None
        b.priority = _int(d.get("priority"), "priority", 1, 8) if b.burst else None
        if b.burst:
            if not (b.burst_download_mbps and b.burst_upload_mbps and b.burst_seconds):
                raise ValidationError("With burst on, enter the burst speeds and the burst time.")
            if b.burst_download_mbps <= b.download_mbps or b.burst_upload_mbps <= b.upload_mbps:
                raise ValidationError("Burst speeds must be higher than the normal speeds.")
            for t, rate, lim in ((b.threshold_download_mbps, b.download_mbps, "download"), (b.threshold_upload_mbps, b.upload_mbps, "upload")):
                if t and t > rate:
                    raise ValidationError(f"The {lim} threshold must not be above the normal {lim} speed, or burst never ends.")
        b.save()
        pushed = {"plans": 0, "routers_failed": []}
        for i in b.packages.select_related("product"):
            b.apply_to(i)
            i.save()
            r = push_plan(i.product)
            pushed["plans"] += 1
            pushed["routers_failed"] += r["routers_failed"]
        audit("catalog.bandwidth_saved", category="catalog", target=b, metadata={"plans_updated": pushed["plans"]})
        return response.Response({**_profile_row(b), "pushed": pushed}, status=200 if pk else 201)

    def delete(self, request, pk):
        self.need_manage()
        b = get_object_or_404(BandwidthProfile, pk=pk)
        n = b.packages.count()
        if n:
            raise ValidationError(f"{n} plan(s) use this bandwidth plan. Move them to another one first.")
        audit("catalog.bandwidth_deleted", category="catalog", metadata={"name": b.name})
        b.delete()
        return response.Response(status=204)


# ---------------------------------------------------------------------------- advanced bandwidth (pools)
def _pool_row(s):
    return {"id": s.id, "name": s.name, "download_kbps": s.download_kbps, "upload_kbps": s.upload_kbps, "is_active": s.is_active,
            "queue": s.queue_name, "used_by": [{"id": i.product_id, "name": i.product.name} for i in s.packages.select_related("product")]}


def pools_script(router=None):
    """RouterOS commands for the shared pools: PCQ types, one parent queue per pool, plan profiles under it."""
    lines = ["# NetPilot advanced bandwidth (shared pools, PCQ)" + (f" for {router.name}" if router else ""),
             "# Each pool is split equally among the users of its plans online right now; each user keeps their plan speed as a ceiling.",
             ":do { /queue type add name=np-pcq-down kind=pcq pcq-classifier=dst-address pcq-rate=0 } on-error={}",
             ":do { /queue type add name=np-pcq-up kind=pcq pcq-classifier=src-address pcq-rate=0 } on-error={}"]
    for s in SharedPool.objects.filter(is_active=True):
        plans = list(s.packages.select_related("product"))
        lines.append(f"# {s.name}: {s.download_kbps // 1000 if s.download_kbps >= 1000 else s.download_kbps}"
                     f"{'M' if s.download_kbps >= 1000 else 'k'} shared — {len(plans)} plan(s)")
        lines.append(f':do {{ /queue simple add name="{s.queue_name}" target=<CUSTOMER-NETWORK> '
                     f'max-limit={s.upload_kbps}k/{s.download_kbps}k queue=np-pcq-up/np-pcq-down comment="NetPilot shared pool" }} on-error={{}}')
        for i in plans:
            path = "/ip hotspot user profile" if i.product.category == "hotspot" else "/ppp profile"
            lines.append(f'{path} set [find name="{i.profile_name}"] parent-queue="{s.queue_name}"')
    lines.append("# Replace <CUSTOMER-NETWORK> with the network your customers are on (e.g. 10.10.0.0/16).")
    return "\n".join(lines) + "\n"


class PoolsView(_Base):
    def get(self, request):
        self.can_view()
        if request.query_params.get("script"):
            from apps.network.models import Router

            r = Router.objects.filter(pk=request.query_params.get("router")).first() if request.query_params.get("router") else None
            return response.Response({"script": pools_script(r)})
        return response.Response({"results": [_pool_row(s) for s in SharedPool.objects.all()]})

    @transaction.atomic
    def post(self, request, pk=None):
        self.need_manage()
        s = get_object_or_404(SharedPool, pk=pk) if pk else SharedPool()
        d = request.data
        s.name = _text(d.get("name", s.name), 60)
        if not s.name:
            raise ValidationError({"name": "Give the pool a name."})
        if SharedPool.objects.filter(name__iexact=s.name).exclude(pk=s.pk).exists():
            raise ValidationError({"name": "Another pool has this name."})
        mult = 1000 if str(d.get("unit", "Mbps")).lower().startswith("m") else 1
        for f in ("download", "upload"):
            v = d.get(f, None)
            if v not in (None, ""):
                setattr(s, f"{f}_kbps", int(_dec(v, f, Decimal("1"), Decimal("100000000")) * mult))
        if not s.download_kbps or not s.upload_kbps:
            raise ValidationError("Enter the shared pool's download and upload.")
        if "is_active" in d:
            s.is_active = _bool(d["is_active"])
        s.save()
        audit("catalog.pool_saved", category="catalog", target=s)
        return response.Response(_pool_row(s), status=200 if pk else 201)

    def delete(self, request, pk):
        self.need_manage()
        s = get_object_or_404(SharedPool, pk=pk)
        n = s.packages.count()
        if n:
            raise ValidationError(f"{n} plan(s) use this pool. Remove it from them first.")
        audit("catalog.pool_deleted", category="catalog", metadata={"name": s.name})
        s.delete()
        return response.Response(status=204)


# ----------------------------------------------------------------------------- QoS + TV plans settings
class PlanSettingsView(_Base):
    def get(self, request):
        self.can_view()
        return response.Response(settings_get())

    def post(self, request):
        self.need_manage()
        cur = SystemSetting.get("plans.qos", {}) or {}
        for k in ("priority_tiers", "tv_hide_main"):
            if k in request.data:
                cur[k] = _bool(request.data[k])
        SystemSetting.objects.update_or_create(key="plans.qos", defaults={"value": cur, "category": "general"})
        audit("catalog.plan_settings", category="catalog", metadata=cur)
        return response.Response(settings_get())


# -------------------------------------------------------------------------------------- hotspot trials
class TrialsView(_Base):
    """Free trial time per hotspot venue (once a day per phone and per device). Owner only: it is free internet."""

    def get(self, request):
        self.can_view("hotspot")
        from apps.hotspot.models import HotspotLocation, HotspotSession

        days = _int(request.query_params.get("days"), "days", 1, 90, blank=7)
        since = timezone.now() - timedelta(days=days)
        rows = HotspotSession.objects.filter(is_free_access=True, started_at__gte=since).select_related("location").order_by("-started_at")
        loc = request.query_params.get("location")
        if loc:
            rows = rows.filter(location_id=loc)
        from apps.hotspot.admin_api import mask

        return response.Response({
            "locations": [{"id": l.id, "name": l.name, "router": l.router.name if l.router_id else "", "free_minutes": l.free_minutes,
                           "used_today": HotspotSession.objects.filter(location=l, is_free_access=True,
                                                                       started_at__gte=timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)).count()}
                          for l in HotspotLocation.objects.select_related("router").order_by("name")],
            "users": [{"id": s.id, "phone": mask(s.phone), "mac": s.mac_address, "location": s.location.name, "started_at": s.started_at,
                       "expires_at": s.expires_at, "status": s.status, "mb": round((s.bytes_in + s.bytes_out) / 1e6, 1)} for s in rows[:500]],
            "can_change": getattr(request.user, "role", "") in OWNER_ROLES})

    def post(self, request):
        self.need_owner()
        from apps.hotspot.models import HotspotLocation

        loc = get_object_or_404(HotspotLocation, pk=request.data.get("location"))
        minutes = _int(request.data.get("free_minutes"), "free_minutes", 0, 240, blank=0)
        old = loc.free_minutes
        loc.free_minutes = minutes
        loc.save(update_fields=["free_minutes"])
        audit("hotspot.trial_changed", category="hotspot", target=loc, changes={"free_minutes": [old, minutes]})
        return response.Response({"id": loc.id, "free_minutes": loc.free_minutes})


# ------------------------------------------------------------------------------------------ plans under FUP
def fup_switch_problem(switch_plan, plan):
    """Why `plan` can't fall back to `switch_plan` when its data runs out (None = fine): the fallback must be the same
    kind of service and slower, otherwise heavy users would get more speed (or a different service) instead of less."""
    if not switch_plan or not plan:
        return None
    if switch_plan.pk == plan.pk:
        return f"{plan.name} can't switch to itself."
    if _kind_of(switch_plan) != _kind_of(plan):
        return (f"{plan.name} is a {_kind_of(plan)} plan but the plan to switch to ({switch_plan.name}) is "
                f"{_kind_of(switch_plan)}. Pick a slower {_kind_of(plan)} plan.")
    a, b = getattr(switch_plan, "internet", None), getattr(plan, "internet", None)
    if a and b and a.download_mbps >= b.download_mbps:
        return (f"The plan to switch to ({switch_plan.name}, {a.download_mbps:g} Mbps) must be slower than "
                f"{plan.name} ({b.download_mbps:g} Mbps). Otherwise heavy users would get the same or more speed.")
    return None


class FupPlansView(_Base):
    def get(self, request):
        self.can_view()
        from apps.ops.models import FupProfile

        return response.Response({"profiles": [{"id": f.id, "name": f.name, "plans": [{"id": i.product_id, "name": i.product.name, "kind": _kind_of(i.product)}
                                                                                       for i in f.plans.select_related("product")]}
                                               for f in FupProfile.objects.all()],
                                  "plans": [{"id": p.id, "name": p.name, "kind": _kind_of(p), "fup_profile": p.internet.fup_profile_id,
                                             "router": _routers_of(p)}
                                            for p in Product.objects.filter(category__in=("internet", "hotspot"), internet__isnull=False)
                                            .select_related("internet", "internet__router").prefetch_related("hotspotlocation_set__router").order_by("name")]})

    @transaction.atomic
    def post(self, request):
        self.need_manage()
        from apps.ops.models import FupProfile

        f = get_object_or_404(FupProfile, pk=request.data.get("profile"))
        ids = [int(x) for x in (request.data.get("plans") or []) if str(x).isdigit()]
        for p in Product.objects.filter(pk__in=ids).select_related("internet"):
            why = fup_switch_problem(f.switch_plan, p)
            if why:
                raise ValidationError({"plans": why})
        InternetPackage.objects.filter(fup_profile=f).exclude(product_id__in=ids).update(fup_profile=None)
        n = InternetPackage.objects.filter(product_id__in=ids, product__category__in=("internet", "hotspot")).update(fup_profile=f)
        audit("ops.fup_plans_set", category="catalog", target=f, metadata={"plans": ids})
        return response.Response({"profile": f.id, "plans": n})


# --------------------------------------------------------------------------------- social media bundles
class SocialView(_Base):
    def get(self, request):
        self.can_view("hotspot")
        pk = [p for p in _qs("hotspot").order_by("sort_order", "price") if p.internet.data_cap_mb]
        apps = (SystemSetting.get("plans.social", {}) or {}).get("apps") or ["whatsapp", "facebook"]
        from apps.ops.services import social_script

        return response.Response({"apps": APPS, "chosen": apps, "packages": [plan_row(p) for p in pk], "script": social_script()})

    @transaction.atomic
    def post(self, request):
        self.need_manage("hotspot")
        apps = [a for a in (request.data.get("apps") or []) if a in APPS]
        ids = [int(x) for x in (request.data.get("packages") or []) if str(x).isdigit()]
        if ids and not apps:
            raise ValidationError({"apps": "Tick at least one app that keeps working."})
        SystemSetting.objects.update_or_create(key="plans.social", defaults={"value": {"apps": apps}, "category": "general"})
        qs = InternetPackage.objects.filter(product__category="hotspot")
        qs.exclude(product_id__in=ids).update(social_apps=[])
        n = 0
        for i in qs.filter(product_id__in=ids):
            if not i.data_cap_mb:
                continue
            i.social_apps = apps
            i.save(update_fields=["social_apps", "updated_at"])
            n += 1
        audit("hotspot.social_bundles_set", category="hotspot", metadata={"apps": apps, "packages": ids})
        out = self.get(request).data
        if _bool(request.data.get("apply")):
            from apps.ops.services import apply_app_rules

            out["applied"] = apply_app_rules("social")
        return response.Response(out)


# ------------------------------------------------------------------------------------- router IP pools
class RouterPoolsView(_Base):
    """The IP pools on a router, to choose a plan's active / expired / static pool from."""

    def get(self, request):
        self.can_view()
        from apps.network import mikrotik
        from apps.network.models import Router, Subnet

        r = get_object_or_404(Router, pk=request.query_params.get("router"))
        names, note = [], ""
        try:
            names = [row.get("name") for row in (mikrotik.call(r, "read_path", "ip/pool") or []) if row.get("name")]
        except Exception as exc:  # noqa: BLE001 — offline / behind Starlink: fall back to the pools NetPilot knows
            note = str(exc)[:200]
        names += [n for n in Subnet.objects.filter(router=r).exclude(pool_name="").values_list("pool_name", flat=True) if n not in names]
        return response.Response({"pools": names, "note": note})


# --------------------------------------------------------------------------------- hotspot trial profiles
class TrialProfilesView(_Base):
    """Hotspot trial profiles (Fast Hotspot "Hotspot Trials"): owner only to change — it is free internet."""

    def get(self, request):
        self.can_view("hotspot")
        from apps.hotspot.admin_api import mask
        from apps.hotspot.models import HotspotSession, HotspotTrial
        from apps.network.models import Router

        rows = [{"id": t.id, "name": t.name, "router": t.router_id, "router_name": t.router.name, "plan": t.plan_id, "plan_name": t.plan.name,
                 "uptime_limit_minutes": t.uptime_limit_minutes, "reset_days": t.reset_days, "is_enabled": t.is_enabled}
                for t in HotspotTrial.objects.select_related("router", "plan")]
        out = {"results": rows, "can_change": getattr(request.user, "role", "") in OWNER_ROLES,
               "routers": [{"id": r.id, "name": r.name, "trial_on": HotspotTrial.objects.filter(router=r, is_enabled=True).exists(),
                            "has_trial": HotspotTrial.objects.filter(router=r).exists()} for r in Router.objects.order_by("name")]}
        rid = request.query_params.get("router")
        if rid:
            t = HotspotTrial.objects.filter(router_id=rid).first()
            days = t.reset_days if t else 1
            ss = (HotspotSession.objects.filter(is_free_access=True, location__router_id=rid,
                                                started_at__gte=timezone.now() - timedelta(days=max(1, days)))
                  .select_related("location").order_by("-started_at")[:500])
            out["users"] = [{"id": x.id, "phone": mask(x.phone), "mac": x.mac_address, "location": x.location.name,
                             "started_at": x.started_at, "status": x.status,
                             "minutes_used": int(((x.ended_at or timezone.now()) - x.started_at).total_seconds() // 60) if x.started_at else 0}
                            for x in ss]
        return response.Response(out)

    @transaction.atomic
    def post(self, request, pk=None, action=None):
        self.need_owner()
        from apps.hotspot.models import HotspotTrial
        from apps.network.models import Router

        if action == "router":  # Trial On/Off for a router
            r = get_object_or_404(Router, pk=request.data.get("router"))
            on = _bool(request.data.get("enabled"))
            n = HotspotTrial.objects.filter(router=r).update(is_enabled=on)
            if on and not n:
                raise ValidationError("Add a trial profile for this router first.")
            audit("hotspot.trial_switched", category="hotspot", target=r, metadata={"enabled": on})
            return response.Response({"router": r.id, "enabled": on})
        t = get_object_or_404(HotspotTrial, pk=pk) if pk else HotspotTrial()
        d = request.data
        t.name = _text(d.get("name", t.name), 80)
        if "router" in d:
            t.router = get_object_or_404(Router, pk=d["router"])
        if "plan" in d:
            t.plan = get_object_or_404(Product, pk=d["plan"], category="hotspot")
        t.uptime_limit_minutes = _int(d.get("uptime_limit_minutes"), "uptime_limit_minutes", 1, 240, blank=t.uptime_limit_minutes)
        t.reset_days = _int(d.get("reset_days"), "reset_days", 1, 365, blank=t.reset_days)
        if not t.name or not t.router_id or not t.plan_id:
            raise ValidationError("Enter the trial name, router and plan.")
        if HotspotTrial.objects.filter(router=t.router).exclude(pk=t.pk).exists():
            raise ValidationError(f"{t.router.name} already has a trial. Edit that one (one trial per router).")
        t.save()
        audit("hotspot.trial_saved", category="hotspot", target=t, metadata={"minutes": t.uptime_limit_minutes, "reset_days": t.reset_days})
        return response.Response({"id": t.id}, status=200 if pk else 201)

    def delete(self, request, pk):
        self.need_owner()
        from apps.hotspot.models import HotspotTrial

        t = get_object_or_404(HotspotTrial, pk=pk)
        audit("hotspot.trial_deleted", category="hotspot", metadata={"name": t.name})
        t.delete()
        return response.Response(status=204)


# ------------------------------------------------- schedule / TV / app-only tables (Save ... / Clear All, batch)
def _routers_of(p):
    i = getattr(p, "internet", None)
    if i and i.router_id:
        return i.router.name
    names = sorted({l.router.name for l in p.hotspotlocation_set.all() if l.router_id})
    return ", ".join(names) or "—"


class PlanOptionsBatchView(_Base):
    def get(self, request):
        self.can_view("hotspot")
        from apps.ops.services import APP_DOMAINS, package_visible

        rows = []
        for p in (_qs("hotspot").prefetch_related("hotspotlocation_set__router").order_by("sort_order", "price")):
            i = p.internet
            rows.append({"id": p.id, "name": p.name, "router": _routers_of(p), "price": str(p.price), "minutes": p.service_minutes,
                         "is_active": p.is_active, "visible_from": p.visible_from, "visible_until": p.visible_until,
                         "visible_days": p.visible_days, "device_pass": p.device_pass, "allowed_apps": i.allowed_apps,
                         "visible_now": package_visible(p)})
        return response.Response({"results": rows, "apps": list(APP_DOMAINS), "settings": settings_get()})

    @transaction.atomic
    def post(self, request):
        self.need_manage("hotspot")
        from apps.ops.services import APP_DOMAINS

        n = 0
        for row in request.data.get("rows") or []:
            p = Product.objects.filter(pk=row.get("id"), category="hotspot").select_related("internet").first()
            if not p:
                continue
            for f in ("visible_from", "visible_until"):
                if f in row:
                    setattr(p, f, row[f] or None)
            if "visible_days" in row:
                p.visible_days = "".join(sorted({c for c in str(row["visible_days"] or "") if c in "0123456"}))
            if "device_pass" in row:
                p.device_pass = _bool(row["device_pass"])
            p.save()
            if "allowed_apps" in row:
                InternetPackage.objects.filter(product=p).update(allowed_apps=[a for a in (row["allowed_apps"] or []) if a in APP_DOMAINS])
            n += 1
        if "tv_hide_main" in request.data:
            cur = SystemSetting.get("plans.qos", {}) or {}
            cur["tv_hide_main"] = _bool(request.data["tv_hide_main"])
            SystemSetting.objects.update_or_create(key="plans.qos", defaults={"value": cur, "category": "general"})
        audit("catalog.plan_options_saved", category="catalog", metadata={"what": request.data.get("what"), "plans": n})
        out = self.get(request).data
        if _bool(request.data.get("apply")):
            from apps.ops.services import apply_app_rules

            out["applied"] = apply_app_rules("apps")
        return response.Response(out)


# --------------------------------------------------------------------------------- prices: sales, history, bulk, capacity
class PlanSalesView(_Base):
    def get(self, request):
        if not (request.user.has_code("catalog.view") or request.user.has_code("hotspot.view") or request.user.has_code("reports.view")):
            raise PermissionDenied("Packages and plans aren't part of your role.")
        from apps.payments.income import can_see

        from .pricing import sales

        days = request.query_params.get("days", "30")
        return response.Response(sales(max(1, min(int(days) if str(days).isdigit() else 30, 365)), show_money=can_see(request.user)))


class PriceHistoryView(_Base):
    def get(self, request):
        self.can_view()
        from .models import PriceChange

        qs = PriceChange.objects.select_related("product", "by")
        if request.query_params.get("product"):
            qs = qs.filter(product_id=request.query_params["product"])
        return response.Response({"results": [
            {"id": c.id, "product": c.product_id, "plan": c.product.name, "kind": "hotspot" if c.product.category == "hotspot" else "plan", "field": c.field, "old": str(c.old) if c.old is not None else None,
             "new": str(c.new) if c.new is not None else None, "by": c.by.get_full_name() if c.by else "NetPilot",
             "reason": c.reason, "at": c.created_at, "undone_at": c.undone_at} for c in qs[:300]]})

    @transaction.atomic
    def post(self, request, pk=None):
        from .models import PriceChange
        from .pricing import undo

        c = get_object_or_404(PriceChange.objects.select_related("product__internet"), pk=pk)
        self.need_manage(_kind_of(c.product))
        p = undo(c, request.user)
        return response.Response({"plan": p.name, "price": str(p.price), "happy_price": str(p.happy_price) if p.happy_price else None})


class BulkPriceView(_Base):
    """Preview, then apply only when asked (confirm=true). Changes the plan price for new sales and renewals; plans
    customers already bought keep running as they are."""

    @transaction.atomic
    def post(self, request):
        from .pricing import bulk_apply, bulk_preview

        d = request.data
        kind = d.get("kind", "hotspot")
        if kind not in KINDS:
            raise ValidationError({"kind": "Choose Wi-Fi, PPPoE or Static plans."})
        self.need_manage(kind)
        qs = _qs(kind).filter(is_active=True)
        ids = [int(x) for x in (d.get("ids") or []) if str(x).isdigit()]
        if ids:
            qs = qs.filter(pk__in=ids)
        products = list(qs.order_by("price"))
        if not products:
            raise ValidationError("No plans to change.")
        mode, value, rnd = d.get("mode", "amount"), d.get("value"), int(d.get("round_to") or 1)
        if rnd not in (1, 5, 10, 50, 100):
            raise ValidationError({"round_to": "Round to 1, 5, 10, 50 or 100."})
        if not d.get("confirm"):
            return response.Response({"preview": True, "results": bulk_preview(products, mode, value, rnd)})
        self.need_owner()  # new prices for everyone: the owner decides
        return response.Response({"preview": False, "results": bulk_apply(products, mode, value, rnd, request.user)})


class CapacityView(_Base):
    def get(self, request):
        self.can_view()
        from .pricing import capacity, capacity_warning

        out = capacity()
        if request.query_params.get("speed"):
            out["warning"] = capacity_warning(request.query_params["speed"])
        return response.Response(out)

    def post(self, request):
        from apps.core.models import SystemSetting

        from .pricing import capacity

        if not (request.user.has_code("catalog.manage") or request.user.has_code("network.manage")):
            raise PermissionDenied("You can't change the internet capacity.")
        cap = _dec(request.data.get("capacity_mbps") or 0, "capacity_mbps", Decimal("0"), Decimal("100000"), blank=Decimal("0"))
        con = _dec(request.data.get("contention") or 10, "contention", Decimal("1"), Decimal("100"), blank=Decimal("10"))
        SystemSetting.objects.update_or_create(key="catalog.capacity", defaults={"value": {"capacity_mbps": float(cap), "contention": float(con)},
                                                                                "category": "catalog"})
        audit("catalog.capacity_set", category="catalog", actor=request.user, metadata={"capacity_mbps": str(cap), "contention": str(con)})
        return response.Response(capacity())
