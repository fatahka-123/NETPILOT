"""Admin → Public hotspot: the operator's view of the hotspot business.

Overview, revenue, M-Pesa payments, subscribers, live sessions (with disconnect), expired sessions, bandwidth and data
bundles per package, package management (live at chosen locations immediately), network monitoring, a one-step
"new location" wizard, and the MikroTik configuration (script + captive-portal page) for each location.

Router passwords never leave the server: the generated script creates its own API user with a password the operator
chooses on the router, and NetPilot only ever stores router credentials encrypted.
"""
import html
import re
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Min, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth, TruncWeek
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.catalog.models import InternetPackage, Product
from apps.core.audit import audit
from apps.network.models import AccessPoint, Router
from apps.payments.income import can_see, show_samples
from apps.payments.models import Payment

from . import services
from .models import HotspotGuest, HotspotLocation, HotspotPurchase, HotspotSession, Voucher

# The M-Pesa prompt reaches the phone over the mobile network, not through the Wi-Fi, so no Safaricom websites need
# to be open before paying. Only exact NetPilot hosts are opened: a "*.domain" entry would give free browsing of
# every site under it (e.g. *.onrender.com or *.co.ke).
SAFARICOM_HOSTS = []



# Hotspot guest addresses: 10.5.48.0/20 around the router's 10.5.50.1 (kept so older setups and links still work).
HS_POOL = "10.5.48.10-10.5.50.0,10.5.50.2-10.5.63.250"
# Before paying, the only things reachable are the sign-in page and M-Pesa — but the sign-in page's address is shared
# with other websites (Render / Cloudflare), so a phone could tunnel the internet through it at the unpaid speed.
# These cap it: 8 MB per connection (then a 1-hour block on anything started before paying) and 40 connections.
UNPAID_DATA_RULES = (
    "/ip firewall filter add chain=forward in-interface=bridge-hotspot connection-mark=np-unpaid connection-bytes=8000000-0 "
    "action=add-src-to-address-list address-list=np-unpaid-heavy address-list-timeout=1h comment=\"NetPilot: too much data before paying\"",
    "/ip firewall filter add chain=forward in-interface=bridge-hotspot connection-mark=np-unpaid src-address-list=np-unpaid-heavy "
    "action=drop comment=\"NetPilot: too much data before paying\"",
    "/ip firewall filter add chain=forward out-interface=bridge-hotspot connection-mark=np-unpaid dst-address-list=np-unpaid-heavy "
    "action=drop comment=\"NetPilot: too much data before paying\"",
    "/ip firewall filter add chain=forward in-interface=bridge-hotspot hotspot=!auth protocol=tcp tcp-flags=syn "
    "connection-limit=40,32 action=drop comment=\"NetPilot: too many connections before paying\"",
)

HS_UPGRADE = [
    "# Already set up with an older NetPilot script (about 240 phones, 1 Mbit/s shared before paying)? These lines",
    "# enlarge it for busy markets. Harmless on a router set up with this script.",
    ":do { /ip address set [find address=\"10.5.50.1/24\"] address=10.5.50.1/20 } on-error={}",
    f":do {{ /ip pool set hs-pool ranges={HS_POOL} }} on-error={{}}",
    ":do { /ip dhcp-server set hs-dhcp lease-time=15m } on-error={}",
    ":do { /ip dhcp-server network set [find address=\"10.5.50.0/24\"] address=10.5.48.0/20 } on-error={}",
    ":do { /queue type add name=np-unpaid-up kind=pcq pcq-rate=1M pcq-classifier=src-address } on-error={}",
    ":do { /queue type add name=np-unpaid-down kind=pcq pcq-rate=1M pcq-classifier=dst-address } on-error={}",
    ":do { /queue simple set np-unpaid target=10.5.48.0/20 max-limit=20M/20M queue=np-unpaid-up/np-unpaid-down } on-error={}",
    "# Data cap before paying (stops tunnelling through the sign-in page's shared web address):",
    *[f":do {{ {rule} }} on-error={{}}" for rule in UNPAID_DATA_RULES],
    "# Note: RouterOS licence level 4 (most hAP/RB routers) allows 200 guests online at once per router, level 5 allows",
    "# 500, level 6 (CCR/CHR) has no limit. For a big market use a level-6 router or one router per ~200 people.",
    "",
]

def _one_line(v):
    """Names typed by staff end up inside router commands and pages: never let them carry a line break."""
    return " ".join(str(v or "").split())


def _int(v, default=0, lo=None, hi=None, field="value"):
    """Whole number from user input; a clear 400 instead of a server error on junk like "abc"."""
    if v in (None, ""):
        v = default
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        raise ValidationError({field: "Enter a whole number."})
    if lo is not None and n < lo:
        raise ValidationError({field: f"Must be at least {lo}."})
    if hi is not None and n > hi:
        n = hi if field in ("limit", "days") else n
        if field not in ("limit", "days"):
            raise ValidationError({field: f"Must be at most {hi}."})
    return n


def _dec(v, default="0", lo=None, hi=None, field="value"):
    from decimal import InvalidOperation
    try:
        n = Decimal(str(default if v in (None, "") else v).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError({field: "Enter a number."})
    if not n.is_finite() or (lo is not None and n < lo) or (hi is not None and n > hi):
        raise ValidationError({field: f"Must be between {lo} and {hi}."})
    return n


def _bool(v):
    return v is True or str(v).strip().lower() in ("1", "true", "yes", "on")


def mask(phone):
    p = str(phone or "")
    if p.startswith("254") and len(p) == 12:
        p = "0" + p[3:]
    return f"{p[:4]}***{p[-3:]}" if len(p) >= 8 else p


def _num(v):
    return float(v or 0)


class _Base(views.APIView):
    permission_classes = [permissions.IsAuthenticated]
    view_code, manage_code = "hotspot.view", "hotspot.manage"

    also_for = ()  # other roles that may read this page (finance sees the money pages)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not (request.user.has_code(self.view_code) or any(request.user.has_code(c) for c in self.also_for)):
            raise PermissionDenied("Public hotspot management isn't part of your role.")

    def need_manage(self):
        if not self.request.user.has_code(self.manage_code):
            raise PermissionDenied("You can view hotspots but not change them.")

    def loc_filter(self, qs, field="location"):
        loc = self.request.query_params.get("location")
        return qs.filter(**{f"{field}_id": loc}) if loc else qs


def _phone_part(text):
    """Digits to look for in stored numbers (2547…): "0712" → "712", "+254 712 000" → "712000"."""
    from apps.accounts.validators import phone_search_part

    return phone_search_part(text)


def _paid(qs=None):
    """Paid purchases. Test purchases stop counting once only real money counts (see payments/income.py)."""
    qs = (qs if qs is not None else HotspotPurchase.objects.all()).filter(status="paid")
    return qs if show_samples() else qs.exclude(is_demo=True).exclude(payments__environment__in=("demo", "sandbox"))


def _sees_payments(user):
    """Single payments' amounts: staff who handle payments. Company totals need finance.view (``can_see``)."""
    return user.has_code("payments.view") or can_see(user)


# ------------------------------------------------------------------------------------------------ overview
class OverviewView(_Base):
    def get(self, request):
        now = timezone.now()
        today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
        active = HotspotSession.objects.filter(status="active", expires_at__gt=now)
        purchases_today = HotspotPurchase.objects.filter(created_at__gte=today)
        paid_today = _paid(purchases_today)
        week = [(today - timedelta(days=i)) for i in range(6, -1, -1)]
        daily = {r["d"]: r for r in _paid(HotspotPurchase.objects.filter(created_at__gte=week[0]))
                 .annotate(d=TruncDate("created_at")).values("d").annotate(rev=Sum("amount"), n=Count("id"))}
        # Counted separately: annotating sessions and purchases together would multiply them.
        live = dict(active.values("location").annotate(n=Count("id")).values_list("location", "n"))
        rev = dict(paid_today.values("location").annotate(s=Sum("amount")).values_list("location", "s"))
        locs = list(HotspotLocation.objects.all())
        for l in locs:
            l.live, l.rev_today = live.get(l.id, 0), rev.get(l.id, 0)
        recent = (HotspotPurchase.objects.select_related("product", "location").order_by("-created_at")[:10])
        routers = Router.objects.filter(Q(role="hotspot") | Q(hotspotlocation__isnull=False)).distinct()
        see, single = can_see(request.user), _sees_payments(request.user)
        return response.Response({
            "money_visible": see, "payments_visible": single,
            "active_customers": active.values("phone").exclude(phone="").distinct().count() or active.count(),
            "active_devices": active.count(),
            **({"revenue_today": str(paid_today.aggregate(s=Sum("amount"))["s"] or 0)} if see else {}),
            "purchases_today": paid_today.count(),
            "pending_today": purchases_today.filter(status="pending").count(),
            "failed_today": purchases_today.filter(status="failed").count(),
            "active_locations": sum(1 for l in locs if l.status == "online" or l.live),
            "total_locations": len(locs),
            "routers_online": routers.filter(status="online").count(), "routers_total": routers.count(),
            # Paid codes the venue router hasn't received yet (it was offline); sent automatically when it's back.
            "codes_waiting_for_router": Voucher.objects.filter(status__in=("sold", "active"), provisioned=False,
                                                               location__router__isnull=False,
                                                               created_at__gte=now - timedelta(days=8)).count(),
            "last_7_days": [{"date": d.date().isoformat(), **({"revenue": _num((daily.get(d.date()) or {}).get("rev"))} if see else {}),
                             "purchases": (daily.get(d.date()) or {}).get("n", 0)} for d in week],
            "recent": [{"id": p.id, "customer": mask(p.phone), "package": p.product.name, "location": p.location.name,
                        **({"amount": str(p.amount)} if single else {}), "status": p.status, "at": p.created_at} for p in recent],
            "locations": [{"id": l.id, "name": l.name, "status": l.status, "live": l.live,
                           **({"revenue_today": str(l.rev_today or 0)} if see else {})} for l in sorted(locs, key=lambda x: (-x.live, x.name))[:12]],
        })


# ------------------------------------------------------------------------------------------------ revenue
class RevenueView(_Base):
    view_code = "finance.view"  # company income: not for network, support or front-desk staff

    def get(self, request):
        period = request.query_params.get("period", "daily")
        spans = {"daily": (TruncDate, 30), "weekly": (TruncWeek, 7 * 12), "monthly": (TruncMonth, 365)}
        trunc, days = spans.get(period, spans["daily"])
        since = timezone.now() - timedelta(days=days)
        qs = self.loc_filter(_paid(HotspotPurchase.objects.filter(created_at__gte=since)))
        series = [{"period": (r["p"].date() if hasattr(r["p"], "date") else r["p"]).isoformat(), "revenue": _num(r["rev"]),
                   "purchases": r["n"]} for r in qs.annotate(p=trunc("created_at")).values("p")
                  .annotate(rev=Sum("amount"), n=Count("id")).order_by("p")]
        total = qs.aggregate(s=Sum("amount"), n=Count("id"))
        by_pkg = [{"package": r["product__name"], "revenue": _num(r["rev"]), "purchases": r["n"]}
                  for r in qs.values("product__name").annotate(rev=Sum("amount"), n=Count("id")).order_by("-rev")]
        by_loc = [{"location": r["location__name"], "revenue": _num(r["rev"]), "purchases": r["n"],
                   "partner_share": round(_num(r["rev"]) * _num(r["location__commission_percent"]) / 100, 2)}
                  for r in qs.values("location__name", "location__commission_percent").annotate(rev=Sum("amount"), n=Count("id")).order_by("-rev")]
        now = timezone.localtime()
        start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        base = self.loc_filter(_paid())
        windows = {"today": start_today, "this_week": start_today - timedelta(days=start_today.weekday()),
                   "this_month": start_today.replace(day=1)}
        return response.Response({
            "period": period, "series": series, "total": str(total["s"] or 0), "purchases": total["n"],
            "average_sale": str(round((total["s"] or 0) / total["n"], 2) if total["n"] else 0),
            "windows": {k: str(base.filter(created_at__gte=v).aggregate(s=Sum("amount"))["s"] or 0) for k, v in windows.items()},
            "by_package": by_pkg, "by_location": by_loc,
        })


# ------------------------------------------------------------------------------------------------ M-Pesa payments
class PaymentsView(_Base):
    also_for = ("finance.view",)

    def get(self, request):
        see_codes = request.user.has_code("hotspot.view")  # finance sees the money, not customers' working Wi-Fi codes
        qs = self.loc_filter(HotspotPurchase.objects.select_related("product", "location", "voucher"))
        p = request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("search"):
            term = p["search"].strip()
            part = _phone_part(term)
            match = Q(payments__mpesa_receipt__icontains=term) if len(term) >= 4 else Q(payments__mpesa_receipt__iexact=term)
            qs = qs.filter((Q(phone__icontains=part) if part else Q(pk__in=[])) | match).distinct()
        if p.get("days"):
            qs = qs.filter(created_at__gte=timezone.now() - timedelta(days=_int(p["days"], 7, 1, 366, "days")))
        counts = {r["status"]: r["n"] for r in qs.values("status").annotate(n=Count("id"))}
        rows, single = [], _sees_payments(request.user)
        for h in qs.order_by("-created_at")[: _int(p.get("limit"), 100, 1, 500, "limit")]:
            pay = h.payments.order_by("-created_at").first()
            rows.append({"id": h.id, "customer": mask(h.phone), "package": h.product.name, "location": h.location.name,
                         **({"amount": str(h.amount)} if single else {}), "status": h.status, "created_at": h.created_at,
                         "mpesa_receipt": getattr(pay, "mpesa_receipt", "") or "",
                         "payment_status": getattr(pay, "status", ""), "payment_id": getattr(pay, "id", None),
                         "reason": getattr(pay, "result_description", "") or "",
                         "environment": getattr(pay, "environment", ""), "voucher": (h.voucher.code if h.voucher else "") if see_codes else ("issued" if h.voucher else "")})
        return response.Response({"counts": {"paid": counts.get("paid", 0), "pending": counts.get("pending", 0),
                                             "failed": counts.get("failed", 0)}, "results": rows})


class PaymentRecheckView(_Base):
    """Ask Safaricom again about a pending payment (for callbacks that never arrived)."""

    also_for = ("finance.view",)

    def post(self, request, pk):
        if not (request.user.has_code(self.manage_code) or request.user.has_code("finance.manage")):
            raise PermissionDenied("You can view payments but not recheck them.")
        h = get_object_or_404(HotspotPurchase, pk=pk)
        pay = h.payments.order_by("-created_at").first()
        if not pay:
            raise ValidationError("This purchase has no M-Pesa payment.")
        from apps.payments.services import verify_pending

        result = verify_pending(pay)
        h.refresh_from_db()
        return response.Response({"purchase_status": h.status, "payment_status": result})


# ------------------------------------------------------------------------------------------------ subscribers
class SubscribersView(_Base):
    def get(self, request):
        now = timezone.now()
        qs = self.loc_filter(HotspotPurchase.objects.exclude(phone=""))
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(phone__icontains=_phone_part(search) or search)
        agg = (qs.values("phone").annotate(purchases=Count("id", filter=Q(status="paid")),
                                           spent=Sum("amount", filter=Q(status="paid")), first=Min("created_at"),
                                           last=Max("created_at")).order_by("-last"))
        total = agg.count()
        rows = list(agg[: _int(request.query_params.get("limit"), 200, 1, 1000, "limit")])
        phones = [r["phone"] for r in rows]
        online = set(HotspotSession.objects.filter(status="active", expires_at__gt=now, phone__in=phones).values_list("phone", flat=True))
        guests = {g.phone: g for g in HotspotGuest.objects.filter(phone__in=phones).select_related("last_location")}
        last_loc = {r["phone"]: r["location__name"] for r in qs.filter(phone__in=phones).order_by("phone", "-created_at")
                    .values("phone", "location__name")}
        out, single = [], _sees_payments(request.user)
        for r in rows:
            g = guests.get(r["phone"])
            out.append({"phone": r["phone"], "customer": mask(r["phone"]), "purchases": r["purchases"], **({"spent": str(r["spent"] or 0)} if single else {}),
                        "first_seen": r["first"], "last_seen": r["last"], "online": r["phone"] in online,
                        "last_location": last_loc.get(r["phone"], ""), "verified": bool(g and g.verified_at),
                        "marketing_consent": bool(g and g.marketing_consent)})
        return response.Response({"count": total, "results": out,
                                  "online_now": HotspotSession.objects.filter(status="active", expires_at__gt=now).values("phone").distinct().count()})


class SubscriberDetailView(_Base):
    def get(self, request, phone):
        buys = HotspotPurchase.objects.filter(phone=phone).select_related("product", "location").order_by("-created_at")[:50]
        sessions = HotspotSession.objects.filter(phone=phone).select_related("location", "voucher__product").order_by("-started_at")[:50]
        single = _sees_payments(request.user)
        return response.Response({
            "customer": mask(phone),
            "purchases": [{"at": b.created_at, "package": b.product.name, "location": b.location.name, **({"amount": str(b.amount)} if single else {}),
                           "status": b.status} for b in buys],
            "sessions": [{"started_at": s.started_at, "ended_at": s.ended_at, "location": s.location.name, "status": s.status,
                          "end_reason": s.get_end_reason_display() if s.end_reason else "", "mb": round((s.bytes_in + s.bytes_out) / 1048576, 1),
                          "package": s.voucher.product.name if s.voucher else ("Free access" if s.is_free_access else "")} for s in sessions],
        })


# ------------------------------------------------------------------------------------------------ live sessions
def _session_row(s, now):
    pkg = getattr(s.voucher.product, "internet", None) if s.voucher else None
    cap = pkg.cap_bytes() if pkg else None
    used = s.bytes_in + s.bytes_out
    return {"id": s.id, "customer": mask(s.phone), "location": s.location.name, "location_id": s.location_id,
            "package": s.voucher.product.name if s.voucher else ("Free access" if s.is_free_access else ""),
            "voucher": s.voucher.code if s.voucher else "", "mac": s.mac_address, "ip": s.ip_address,
            "started_at": s.started_at, "expires_at": s.expires_at,
            "minutes_left": max(0, int((s.expires_at - now).total_seconds() // 60)), "mb_used": round(used / 1048576, 1),
            "mb_cap": round(cap / 1048576) if cap else None, "speed": pkg.rate_limit() if pkg else "",
            "usage_synced_at": s.usage_synced_at, "free": s.is_free_access}


class LiveSessionsView(_Base):
    def get(self, request):
        now = timezone.now()
        qs = self.loc_filter(HotspotSession.objects.filter(status="active", expires_at__gt=now)
                             .select_related("location", "voucher__product__internet")).order_by("expires_at")
        return response.Response({"count": qs.count(), "results": [_session_row(s, now) for s in qs[:500]]})


class DisconnectView(_Base):
    def post(self, request, pk):
        self.need_manage()
        s = get_object_or_404(HotspotSession.objects.select_related("voucher", "location__router"), pk=pk, status="active")
        try:
            services.end_session(s, "staff", actor=request.user)
        except Exception as exc:  # noqa: BLE001
            raise ValidationError(f"The router didn't respond ({exc}). The session stays open and is retried automatically.")
        audit("hotspot.session_disconnected", target=s, metadata={"voucher": s.voucher.code if s.voucher else "",
                                                                  "location": s.location.name})
        return response.Response({"ok": True})


# ------------------------------------------------------------------------------------------------ expired
class ExpiredView(_Base):
    def get(self, request):
        now = timezone.now()
        day = now - timedelta(hours=24)
        overdue = HotspotSession.objects.filter(status="active", expires_at__lte=now).select_related("location", "voucher")
        recent = (self.loc_filter(HotspotSession.objects.filter(status__in=["expired", "terminated"], ended_at__gte=now - timedelta(days=7)))
                  .select_related("location", "voucher__product", "ended_by").order_by("-ended_at")[:200])
        reasons = {r["end_reason"] or "time_up": r["n"] for r in HotspotSession.objects.filter(ended_at__gte=day)
                   .values("end_reason").annotate(n=Count("id"))}
        return response.Response({
            "ended_24h": sum(reasons.values()), "by_reason_24h": reasons,
            "waiting": [{"id": s.id, "customer": mask(s.phone), "location": s.location.name, "voucher": s.voucher.code if s.voucher else "",
                         "expired_at": s.expires_at, "minutes_overdue": int((now - s.expires_at).total_seconds() // 60)} for s in overdue[:100]],
            "recent": [{"id": s.id, "customer": mask(s.phone), "location": s.location.name,
                        "package": s.voucher.product.name if s.voucher else ("Free access" if s.is_free_access else ""),
                        "started_at": s.started_at, "ended_at": s.ended_at,
                        "reason": s.get_end_reason_display() if s.end_reason else "Time used up",
                        "by": (s.ended_by.get_full_name() or s.ended_by.email) if s.ended_by else "Automatic",
                        "mb": round((s.bytes_in + s.bytes_out) / 1048576, 1)} for s in recent],
            "checks": "Time is checked every minute and data bundles every 3 minutes; the router also enforces both itself.",
        })

    def post(self, request):
        self.need_manage()
        n = services.expire_sessions()
        u = services.sync_usage()
        return response.Response({"expired": n, "data_cap_ended": u["ended"], "usage_updated": u["updated"]})


# ------------------------------------------------------------------------------------------------ packages & bandwidth
def _pkg_row(p):
    i = getattr(p, "internet", None)
    return {"id": p.id, "code": p.code, "name": p.name, "price": str(p.price), "minutes": p.service_minutes,
            "is_active": p.is_active, "download_mbps": _num(i.download_mbps) if i else None,
            "upload_mbps": _num(i.upload_mbps) if i else None, "data_cap_mb": i.data_cap_mb if i else None,
            "devices": (i.max_devices or 1) if i else 1, "rate_limit": i.rate_limit() if i else "",
            "profile": i.profile_name if i else "", "locations": [{"id": l.id, "name": l.name} for l in p.hotspotlocation_set.all()],
            "sold_30d": p._sold if hasattr(p, "_sold") else None}


def _push_profiles(product):
    """Update the speed profile on every router-API venue offering this package (RADIUS venues read it per login)."""
    from apps.network import mikrotik

    pkg, done, failed = product.internet, 0, []
    for loc in product.hotspotlocation_set.select_related("router").filter(router__isnull=False):
        if loc.router.provisioning_method == "radius":
            continue
        try:
            mikrotik.call(loc.router, "ensure_hotspot_profile", pkg.profile_name, pkg.rate_limit(), pkg.max_devices or 1)
            done += 1
        except Exception:  # noqa: BLE001
            failed.append(loc.router.name)
    return {"routers_updated": done, "routers_failed": failed}


class PackagesView(_Base):
    def get(self, request):
        since = timezone.now() - timedelta(days=30)
        qs = (Product.objects.filter(category="hotspot").select_related("internet").prefetch_related("hotspotlocation_set")
              .annotate(_sold=Count("hotspotpurchase", filter=Q(hotspotpurchase__status="paid", hotspotpurchase__created_at__gte=since)))
              .order_by("price"))
        return response.Response({"results": [_pkg_row(p) for p in qs]})

    @transaction.atomic
    def post(self, request):
        self.need_manage()
        d = request.data
        name = str(d.get("name") or "").strip()[:120]
        price = _dec(d.get("price"), "0", 0, 100000, "price")
        minutes = _int(d.get("minutes"), 0, 0, 60 * 24 * 366, "minutes")
        if not name or price <= 0 or minutes <= 0:
            raise ValidationError("Give the package a name, a price above zero and a duration in minutes.")
        code = slugify(d.get("code") or f"wifi-{name}")[:40]
        if Product.objects.filter(code=code).exists():
            code = f"{code[:34]}-{timezone.now():%H%M%S}"
        p = Product.objects.create(code=code, name=name, category="hotspot", audience="all", price=price,
                                   billing_period="hour", duration_minutes=minutes, is_active=True,
                                   description=d.get("description", "") or f"{name} of Wi-Fi.")
        InternetPackage.objects.create(product=p, service_type="hotspot", download_mbps=_dec(d.get("download_mbps"), "5", Decimal("0.1"), 10000, "download_mbps"),
                                       upload_mbps=_dec(d.get("upload_mbps"), "2", Decimal("0.1"), 10000, "upload_mbps"),
                                       data_cap_mb=_int(d.get("data_cap_mb"), 0, 0, 10_000_000, "data_cap_mb") or None,
                                       max_devices=_int(d.get("devices"), 1, 1, 50, "devices"))
        locs = HotspotLocation.objects.filter(pk__in=d.get("locations") or [])
        for loc in locs:
            loc.packages.add(p)
        audit("hotspot.package_created", target=p, metadata={"price": str(price), "minutes": minutes,
                                                             "locations": [l.name for l in locs]})
        p.refresh_from_db()
        return response.Response(_pkg_row(p), status=201)


class PackageDetailView(_Base):
    @transaction.atomic
    def patch(self, request, pk):
        self.need_manage()
        p = get_object_or_404(Product.objects.select_related("internet"), pk=pk, category="hotspot")
        d, i = request.data, p.internet
        changed = {}
        for f, cast in (("name", lambda v: str(v).strip()[:120]), ("price", lambda v: _dec(v, "0", 0, 100000, "price")), ("is_active", _bool)):
            if f in d:
                setattr(p, f, cast(d[f]))
                changed[f] = str(d[f])
        if "minutes" in d:
            p.duration_minutes = _int(d["minutes"], 0, 0, 60 * 24 * 366, "minutes")
            changed["minutes"] = d["minutes"]
        if p.price <= 0 or p.service_minutes <= 0:
            raise ValidationError("Price and duration must be above zero.")
        p.save()
        speed_changed = False
        for f in ("download_mbps", "upload_mbps"):
            if f in d:
                setattr(i, f, _dec(d[f], "1", Decimal("0.1"), 10000, f))
                speed_changed = True
        if "data_cap_mb" in d:
            i.data_cap_mb = _int(d["data_cap_mb"], 0, 0, 10_000_000, "data_cap_mb") or None
        if "devices" in d:
            i.max_devices = _int(d["devices"], 1, 1, 50, "devices")
            speed_changed = True
        i.save()
        if "locations" in d:
            p.hotspotlocation_set.set(HotspotLocation.objects.filter(pk__in=d["locations"] or []))
        pushed = _push_profiles(p) if speed_changed else None
        audit("hotspot.package_updated", target=p, changes={k: v for k, v in d.items() if k != "locations"})
        p = Product.objects.select_related("internet").prefetch_related("hotspotlocation_set").get(pk=p.pk)
        return response.Response({**_pkg_row(p), "pushed": pushed})


# ------------------------------------------------------------------------------------------------ monitoring
class MonitoringView(_Base):
    def get(self, request):
        now = timezone.now()
        routers = (Router.objects.filter(Q(role="hotspot") | Q(hotspotlocation__isnull=False)).distinct()
                   .prefetch_related("hotspotlocation_set", "access_points"))
        aps = AccessPoint.objects.filter(router__in=routers).select_related("router")
        return response.Response({
            "routers": [{"id": r.id, "name": r.name, "status": r.status, "host": r.host, "method": r.provisioning_method,
                         "model": r.model, "routeros": r.routeros_version, "last_seen_at": r.last_seen_at,
                         "minutes_since_seen": int((now - r.last_seen_at).total_seconds() // 60) if r.last_seen_at else None,
                         "cpu": r.cpu_load, "memory": r.memory_used_percent, "uptime_hours": round((r.uptime_seconds or 0) / 3600, 1),
                         "active_sessions": r.active_sessions, "error": r.last_poll_error, "has_credentials": bool(r.api_username),
                         "locations": [l.name for l in r.hotspotlocation_set.all()], "access_points": r.access_points.count()}
                        for r in routers],
            "access_points": [{"id": a.id, "name": a.name, "router": a.router.name if a.router else "", "ssid": a.ssid,
                               "status": getattr(a, "status", ""), "clients": a.connected_clients, "max_clients": a.max_clients,
                               "load_percent": round(100 * a.connected_clients / a.max_clients) if a.max_clients else 0,
                               "ip": a.ip_address, "mac": a.mac_address} for a in aps],
            "locations": [{"id": l.id, "name": l.name, "status": l.status, "router": l.router.name if l.router else "",
                           "router_status": l.router.status if l.router else "none",
                           "live": l.sessions.filter(status="active", expires_at__gt=now).count()}
                          for l in HotspotLocation.objects.select_related("router")],
        })

    def post(self, request):
        """Check every hotspot router now."""
        self.need_manage()
        from apps.network.monitoring import poll_router

        results = {}
        for r in Router.objects.filter(Q(role="hotspot") | Q(hotspotlocation__isnull=False)).distinct():
            try:
                poll_router(r)
                r.refresh_from_db()
                results[r.name] = r.status
            except Exception as exc:  # noqa: BLE001
                results[r.name] = f"error: {exc}"[:120]
        for loc in HotspotLocation.objects.select_related("router"):
            if loc.router:
                new = "online" if loc.router.status == "online" else "offline" if loc.router.status in ("offline", "down") else loc.status
                if new != loc.status:
                    loc.status = new
                    loc.save(update_fields=["status"])
        return response.Response({"checked": results})


# ------------------------------------------------------------------------------------------------ new location wizard
class LocationSetupView(_Base):
    """Create a location, register or pick its MikroTik router, choose packages — live on the portal immediately."""

    @transaction.atomic
    def post(self, request):
        self.need_manage()
        d = request.data
        name = _one_line(d.get("name"))[:120]
        color = str(d.get("portal_color") or "#1E7BFF").strip()
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?|#[0-9A-Fa-f]{3}", color):
            raise ValidationError({"portal_color": "Use a colour like #1E7BFF."})
        if not name or not (d.get("address") or "").strip():
            raise ValidationError("Enter the location's name and address.")
        slug = slugify(d.get("slug") or name)[:50] or "hotspot"
        base, n = slug, 2
        while HotspotLocation.objects.filter(slug=slug).exists():
            slug, n = f"{base}-{n}", n + 1
        router = None
        if d.get("router"):
            router = get_object_or_404(Router, pk=d["router"])
        elif (d.get("new_router") or {}).get("name"):
            nr = d["new_router"]
            from apps.network.validators import validate_router_host

            host = validate_router_host(nr.get("host"))
            router = Router(name=_one_line(nr["name"])[:100], role="hotspot", host=host, identity=f"netpilot-{slug[:40]}",
                            api_port=_int(nr.get("api_port"), 8729, 1, 65535, "api_port"),
                            use_ssl=bool(nr.get("use_ssl", True)), api_username=(nr.get("api_username") or "").strip(),
                            provisioning_method=nr.get("method") or "radius", model=nr.get("model", ""))
            if nr.get("api_password"):
                router.api_password = nr["api_password"]
            router.save()
            audit("network.router_registered", target=router, metadata={"host": router.host, "via": "hotspot setup"})
        loc = HotspotLocation.objects.create(
            name=name, slug=slug, venue_type=d.get("venue_type") or "other", address=d["address"].strip(),
            latitude=d.get("latitude") or None, longitude=d.get("longitude") or None, router=router,
            partner_id=d.get("partner") or None, commission_percent=d.get("commission_percent") or 20,
            free_minutes=_int(d.get("free_minutes"), 0, 0, 240, "free_minutes"),
            portal_title=_one_line(d.get("portal_title"))[:120] or f"{name} Wi-Fi",
            portal_welcome=d.get("portal_welcome", ""), portal_color=color,
            login_url=d.get("login_url", ""), status="online" if router and router.status == "online" else "unknown")
        pkgs = Product.objects.filter(category="hotspot", is_active=True, pk__in=d.get("packages") or [])
        loc.packages.set(pkgs)
        audit("hotspot.location_created", target=loc, metadata={"router": router.name if router else "",
                                                               "packages": [p.name for p in pkgs]})
        site = settings.PUBLIC_SITE_URL.rstrip("/")
        return response.Response({"id": loc.id, "slug": loc.slug, "name": loc.name, "portal_url": f"{site}/wifi/{loc.slug}",
                                  "router": router.name if router else "", "packages": [p.name for p in pkgs],
                                  "script_url": f"/hotspot/admin/locations/{loc.id}/router-script/"}, status=201)


# ------------------------------------------------------------------------------------------------ MikroTik configuration
def _hosts():
    from urllib.parse import urlparse

    site = urlparse(settings.PUBLIC_SITE_URL).hostname or "netpilot.example"
    api = urlparse(getattr(settings, "PUBLIC_API_URL", "") or settings.PUBLIC_SITE_URL).hostname or site
    return site, api


def router_script(loc):
    site, api = _hosts()
    portal = f"https://{site}/wifi/{loc.slug}"
    use_radius = not loc.router or loc.router.provisioning_method == "radius"
    garden = sorted({site, api, *SAFARICOM_HOSTS})
    lines = [
        f"# NetPilot public hotspot — {_one_line(loc.name)} ({loc.slug})",
        "# Paste into the router terminal (Winbox → New Terminal). Replace values in <ANGLE BRACKETS> first.",
        "# Assumes: ether1 = Starlink/WAN, bridge-hotspot = the guest Wi-Fi / access point ports.",
        "",
        "# 0. Internet from Starlink, shared to guests (NAT). Skip if this router already has it (e.g. the site router).",
        "/ip dhcp-client add interface=ether1 disabled=no comment=\"NetPilot: Starlink WAN\"",
        "/ip firewall nat add chain=srcnat out-interface=ether1 action=masquerade comment=\"NetPilot: share Starlink\"",
        "",
        "# 1. Guest network, addresses (DHCP) and name lookups (DNS). Sized for busy markets: about 4,000 phone",
        "#    addresses, and an address is freed 15 minutes after a phone leaves (paid phones renew without noticing).",
        "/interface bridge add name=bridge-hotspot comment=\"NetPilot guests\"",
        f"/ip address add address=10.5.50.1/20 interface=bridge-hotspot",
        f"/ip pool add name=hs-pool ranges={HS_POOL}",
        "/ip dhcp-server add name=hs-dhcp interface=bridge-hotspot address-pool=hs-pool lease-time=15m disabled=no",
        "/ip dhcp-server network add address=10.5.48.0/20 gateway=10.5.50.1 dns-server=10.5.50.1",
        "/ip dns set allow-remote-requests=yes servers=1.1.1.1,8.8.8.8",
        "/ip dns static add name=wifi.login address=10.5.50.1 comment=\"Type wifi.login if the page doesn't open\"",
        "",
        "# 2. Hotspot (captive portal and access control). No MAC auto-login: on open Wi-Fi a device's MAC can be",
        "#    copied, which would let a stranger ride on someone else's paid time.",
        "/ip hotspot profile add name=netpilot hotspot-address=10.5.50.1 dns-name=wifi.login html-directory=hotspot "
        f"login-by=http-pap,http-cookie http-cookie-lifetime=3h use-radius={'yes' if use_radius else 'no'} radius-accounting={'yes' if use_radius else 'no'} "
        "radius-interim-update=5m",
        "/ip hotspot add name=netpilot interface=bridge-hotspot address-pool=hs-pool profile=netpilot disabled=no",
        "",
        "# 3. Walled garden: what guests can reach BEFORE paying (the NetPilot portal and Safaricom M-Pesa)",
        *[f"/ip hotspot walled-garden add dst-host={h} comment=NetPilot" for h in garden],
        "#    Web traffic only (ports 80/443): the NetPilot site shares its addresses with other websites, so other",
        "#    kinds of traffic to those addresses must not get through for free.",
        *[f"/ip hotspot walled-garden ip add action=accept dst-host={h} protocol=tcp dst-port=80,443 comment=NetPilot"
          for h in sorted({site, api})],
        "",
        "# 3b. Stop free-internet tricks before payment:",
        "#     - before paying, each phone gets up to 1 Mbit/s (all unpaid phones together up to 20 Mbit/s): enough for the",
        "#       buy page and M-Pesa even when hundreds of people arrive at once, while nothing else is reachable anyway;",
        ":do { /queue type add name=np-unpaid-up kind=pcq pcq-rate=1M pcq-classifier=src-address } on-error={}",
        ":do { /queue type add name=np-unpaid-down kind=pcq pcq-rate=1M pcq-classifier=dst-address } on-error={}",
        "/ip firewall mangle add chain=prerouting in-interface=bridge-hotspot hotspot=!auth connection-state=new "
        "action=mark-connection new-connection-mark=np-unpaid comment=\"NetPilot: started before paying\"",
        "/ip firewall mangle add chain=forward connection-mark=np-unpaid action=mark-packet new-packet-mark=np-unpaid "
        "passthrough=no comment=\"NetPilot: started before paying\"",
        "/queue simple add name=np-unpaid target=10.5.48.0/20 packet-marks=np-unpaid max-limit=20M/20M "
        "queue=np-unpaid-up/np-unpaid-down "
        "comment=\"NetPilot: guests who haven't paid\"",
        "#     - before paying, a phone can move only a little data (the buy page and M-Pesa are small). The sign-in page's",
        "#       web address is shared with other websites, so without this someone could tunnel the internet through it:",
        "#       a connection that passes 8 MB puts the phone on a 1-hour block for anything started before paying, and",
        "#       no phone may open more than 40 connections at once before paying.",
        *[f":do {{ {rule} }} on-error={{}}" for rule in UNPAID_DATA_RULES],
        "#     - name lookups (DNS) before payment are rate-limited, so internet can't be tunnelled through DNS;",
        *[f":do {{ {rule} place-before=0 }} on-error={{ {rule} }}" for rule in (
            "/ip firewall filter add chain=input in-interface=bridge-hotspot hotspot=!auth protocol=udp dst-port=53,64872 "
            "action=drop comment=\"NetPilot: DNS flood before payment\"",
            "/ip firewall filter add chain=input in-interface=bridge-hotspot hotspot=!auth protocol=udp dst-port=53,64872 "
            "limit=20,40:packet action=accept comment=\"NetPilot: normal DNS before payment\"")],
        "#     - no IPv6 for guests (the hotspot only checks IPv4, IPv6 would skip it);",
        ":do { /ipv6 firewall filter add chain=forward in-interface=bridge-hotspot action=drop comment=\"NetPilot: no IPv6 bypass\" } on-error={}",
        "#     - guests can't reach the router's own settings pages.",
        "/ip firewall filter add chain=input in-interface=bridge-hotspot protocol=tcp dst-port=8291,8728,8729,22,23,21 "
        "action=drop comment=\"NetPilot: guests can't manage the router\"",
        "#     Devices that must be online without paying (venue till, camera, access point): add them in NetPilot",
        "#     (Hotspot → Locations → Free devices allowed) BEFORE adding an IP binding here, or NetPilot flags them.",
        "",
    ]
    if use_radius:
        ident = (loc.router.identity if loc.router else "") or f"netpilot-{loc.slug}"
        lines += [
            "# 4. RADIUS: NetPilot decides who may log in, for how long and how much data.",
            "#    The router's name must match NetPilot so codes only work at the venue they were bought for.",
            f"/system identity set name={ident}",
            "#    RADIUS goes through the NetPilot tunnel (set up with the site-router script: NOC → Routers → Setup script).",
            f"/radius add service=hotspot address=10.88.0.1 secret=<RADIUS-SHARED-SECRET> timeout=3s comment=NetPilot",
            "/radius incoming set accept=yes port=3799",
            "",
        ]
    lines += [
        "# 5. A limited API user for NetPilot (never use the admin account). Choose a strong password on the router",
        "#    and type it into NetPilot → Public hotspot → MikroTik routers; it is stored encrypted and never shown.",
        "/user group add name=netpilot policy=read,write,api,!ftp,!ssh,!telnet,!winbox,!web,!password,!policy,!reboot,!sensitive",
        "/user add name=netpilot group=netpilot password=<CHOOSE-A-STRONG-PASSWORD>",
        "/ip service set api-ssl disabled=no port=8729",
        "/ip service set api disabled=yes",
        "# Only the NetPilot server / management VPN may reach the API:",
        "/ip service set api-ssl address=<NETPILOT-SERVER-OR-VPN-SUBNET>",
        "",
        "# 6. Recommended: reach this router over a private management VPN (WireGuard) rather than the open internet.",
        "# 7. Upload the NetPilot sign-in page: Files → hotspot/ → replace login.html with the one from NetPilot.",
        "",
        "# 8. Busy markets",
        *HS_UPGRADE,
        "# Guests' phones: most show a 'Sign in to Wi-Fi' notice. If not, open any http:// page or type wifi.login,",
        f"# or go to {portal}",
    ]
    return "\n".join(lines) + "\n"


def login_page(loc):
    """MikroTik hotspot login.html: sends the phone straight to the NetPilot portal with the router's details."""
    site, _ = _hosts()
    portal = f"https://{site}/wifi/{loc.slug}"
    # Escape the title for HTML, and its "$" so the router can't read it as one of its own $(variables).
    title = html.escape(_one_line(loc.portal_title)).replace("$", "&#36;")
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<meta http-equiv="refresh" content="0; url={portal}?mac=$(mac-esc)&ip=$(ip)&link-login-only=$(link-login-only-esc)&dst=$(link-orig-esc)">
<style>body{{font-family:system-ui,sans-serif;text-align:center;padding:40px 16px;color:#0b1f3a}}a{{color:#1E7BFF;font-weight:600}}</style>
</head><body>
<h1>{title}</h1>
<p>Opening the Wi-Fi sign-in page…</p>
<p><a href="{portal}?mac=$(mac-esc)&ip=$(ip)&link-login-only=$(link-login-only-esc)&dst=$(link-orig-esc)">Tap here if it doesn't open</a></p>
$(if error)<p style="color:#c00">$(error)</p>$(endif)
</body></html>
"""


class RouterScriptView(_Base):
    def get(self, request, pk):
        self.need_manage()
        loc = get_object_or_404(HotspotLocation.objects.select_related("router"), pk=pk)
        kind = request.query_params.get("file", "script")
        if kind == "login":
            body, ctype, fname = login_page(loc), "text/html", "login.html"
        else:
            body, ctype, fname = router_script(loc), "text/plain", f"netpilot-hotspot-{loc.slug}.rsc"
        audit("hotspot.router_config_downloaded", target=loc, metadata={"file": fname})
        resp = HttpResponse(body, content_type=f"{ctype}; charset=utf-8")
        if request.query_params.get("download"):
            resp["Content-Disposition"] = f'attachment; filename="{fname}"'
        return resp


class SetupChecklistView(_Base):
    """Technical readiness per component (what's configured, what's missing)."""

    def get(self, request):
        from apps.core.integrations import integration_mode
        from apps.payments.mpesa_config import active_environment

        site, api = _hosts()
        https = settings.PUBLIC_SITE_URL.startswith("https://")
        hs_routers = Router.objects.filter(Q(role="hotspot") | Q(hotspotlocation__isnull=False)).distinct()
        items = [
            {"component": "MikroTik RouterOS Hotspot", "purpose": "Captive portal and access control",
             "ok": hs_routers.filter(status="online").exists(),
             "detail": f"{hs_routers.filter(status='online').count()} of {hs_routers.count()} hotspot routers online"},
            {"component": "DHCP", "purpose": "Gives each phone an address", "ok": None,
             "detail": "Set up by the router script (about 4,000 addresses, 15-minute leases)"},
            {"component": "DNS", "purpose": "Resolves the portal and wifi.login", "ok": None,
             "detail": "Set up by the router script (wifi.login → router, public DNS upstream)"},
            {"component": "RADIUS / FreeRADIUS", "purpose": "Central login, time, data and accounting",
             "ok": integration_mode("freeradius") in ("live", "sandbox"), "detail": f"Mode: {integration_mode('freeradius')}"},
            {"component": "Backend API", "purpose": "Connects website, payments and routers", "ok": True, "detail": api},
            {"component": "Safaricom Daraja", "purpose": "M-Pesa prompts and payment confirmations",
             "ok": active_environment() in ("sandbox", "live"), "detail": f"M-Pesa mode: {active_environment()}"},
            {"component": "Database", "purpose": "Packages, customers, payments, sessions",
             "ok": settings.DATABASES["default"]["ENGINE"].endswith("postgresql"),
             "detail": "Permanent" if settings.DATABASES["default"]["ENGINE"].endswith("postgresql") else
             "Temporary — data is wiped on restart; move to a permanent database before going live"},
            {"component": "HTTPS / SSL", "purpose": "Secures the portal and API", "ok": https, "detail": settings.PUBLIC_SITE_URL},
        ]
        security = [
            {"rule": "Only verified M-Pesa payments activate internet", "ok": True,
             "how": "Amount checked, Safaricom queried, receipt used once"},
            {"rule": "No MikroTik admin credentials in the browser", "ok": True,
             "how": "Router passwords are write-only and encrypted; the script creates a limited API user"},
            {"rule": "Callbacks authenticated and processed once", "ok": True,
             "how": "Secret callback key + Safaricom address check; duplicates ignored; fake ones alerted"},
            {"rule": "Portal and payments reachable before login (walled garden)", "ok": None,
             "how": f"Router script allows {site}, {api} and Safaricom hosts"},
            {"rule": "Protection against fake confirmations and unauthorised sessions", "ok": True,
             "how": "Sessions are only created by NetPilot after a verified payment, voucher or OTP"},
            {"rule": "Private router-to-server link", "ok": None, "how": "API over SSL only from the server/VPN; WireGuard recommended"},
            {"rule": "Automatic recovery", "ok": True,
             "how": "Unconfirmed payments re-checked with Safaricom; failed activations and disconnects retried every 1–3 minutes"},
        ]
        return response.Response({"components": items, "security": security})
