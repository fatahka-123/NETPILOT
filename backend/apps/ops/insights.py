"""Dashboard extras and Company Progress: getting-started checklist, greeting, per-type online/offline/expired
tiles, live router cards, traffic in the last hour, top users (day/week), yearly analytics, data averages and
revenue per router, recent transactions, best sellers, voucher stock and users by service type."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import ExtractMonth, TruncDate
from django.utils import timezone

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _local_today():
    return timezone.localtime(timezone.now()).replace(hour=0, minute=0, second=0, microsecond=0)


def _hms(seconds):
    if seconds is None:
        return None
    s = int(seconds)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m = s // 60
    return f"{d}d {h}h" if d else f"{h}h {m}m" if h else f"{m}m"


# ------------------------------------------------------------------------------------------------ checklist
def checklist():
    from apps.catalog.models import Product
    from apps.core.models import IntegrationConfig
    from apps.network.models import Router
    from apps.payments.models import Payment

    mpesa = IntegrationConfig.objects.filter(kind="mpesa").first()
    sms = IntegrationConfig.objects.filter(kind="sms").first()
    steps = [
        ("package", "Create your first package", "/admin/packages", Product.objects.filter(is_active=True, category__in=("internet", "hotspot")).exists()),
        ("router", "Connect a MikroTik router", "/admin/ops/self-install", Router.objects.filter(status="online").exists()),
        ("payments", "Connect M-Pesa (live)", "/admin/settings", bool(mpesa and mpesa.mode == "live")),
        ("test_payment", "Complete a test payment", "/admin/finance", Payment.objects.filter(status="completed").exists()),
        ("sms", "Connect your SMS gateway", "/admin/ops/sms-setup", bool(sms and sms.mode == "live")),
    ]
    return {"steps": [{"key": k, "label": l, "href": h, "done": d} for k, l, h, d in steps], "done": sum(1 for s in steps if s[3]), "total": len(steps)}


# ------------------------------------------------------------------------------------------------ dashboard extras
def dashboard_extras(user, router_id=None):
    from apps.hotspot.models import HotspotSession, Voucher
    from apps.network.models import MetricSample, Router, UsageRecord
    from apps.payments.models import Payment
    from apps.subscriptions.models import Subscription

    from .services import online_logins

    now = timezone.now()
    today = _local_today()
    online = online_logins()
    routers = Router.objects.filter(is_managed=True).order_by("name")
    if router_id:
        routers = routers.filter(pk=router_id)
    routers = list(routers)

    # --- per-type tiles
    subs = Subscription.objects.filter(package__category="internet").select_related("package__internet", "pppoe")
    if router_id:
        subs = subs.filter(pppoe__router=router_id)
    tiles = {}
    for st in ("pppoe", "static"):
        s = subs.filter(package__internet__service_type=st)
        active = [x for x in s.filter(status__in=("active", "grace")) if getattr(x, "pppoe", None)]
        on = sum(1 for x in active if x.pppoe.username in online)
        tiles[st] = {"online": on, "offline": len(active) - on, "expired": s.filter(status__in=("expired", "suspended")).count()}
    hs = HotspotSession.objects.all()
    vs = Voucher.objects.all()
    if router_id:
        hs = hs.filter(location__router=router_id)
        vs = vs.filter(location__router=router_id)
    live = hs.filter(status="active", expires_at__gt=now)
    live_codes = set(live.exclude(voucher=None).values_list("voucher_id", flat=True))
    running_codes = vs.filter(status="active", expires_at__gt=now)
    tiles["hotspot"] = {"online": live.count(), "offline": running_codes.exclude(pk__in=live_codes).count(),
                        "expired": vs.filter(status="expired", expires_at__gte=now - timedelta(days=1)).count()}
    from apps.customers.models import Customer

    tiles["total_subscribers"] = Customer.objects.count()
    tiles["total_active"] = sum(1 for _ in subs.filter(status__in=("active", "grace"))) + running_codes.count()

    # --- router cards
    per_router_ppp = defaultdict(int)
    for v in online.values():
        per_router_ppp[v.get("router")] += 1
    hs_per_router = dict(live.values_list("location__router").annotate(n=Count("id")))
    cards = []
    for r in routers:
        off = r.status != "online"
        cards.append({"id": r.id, "name": r.name, "status": r.status, "model": r.model,
                      "offline_for": _hms((now - r.last_seen_at).total_seconds()) if off and r.last_seen_at else ("never seen" if off else None),
                      "uptime": _hms(r.uptime_seconds) if not off else None, "cpu": r.cpu_load,
                      "memory_free": round(100 - r.memory_used_percent, 1) if r.memory_used_percent is not None else None,
                      "link": {"agent": "Site agent", "vpn": "VPN"}.get(r.management, "Direct"),
                      "hotspot_now": hs_per_router.get(r.id, 0), "pppoe_now": per_router_ppp.get(r.name, 0)})
    offline_routers = [c["name"] for c in cards if c["status"] != "online"]

    # --- traffic last hour (5-minute steps) from router samples
    since = now - timedelta(hours=1)
    samples = MetricSample.objects.filter(source_type="router", metric__in=("rx_bps", "tx_bps"), recorded_at__gte=since)
    if router_id:
        samples = samples.filter(source_id=router_id)
    buckets = defaultdict(lambda: {"rx": [], "tx": []})
    for m in samples.values("metric", "value", "recorded_at", "source_id"):
        k = int((m["recorded_at"] - since).total_seconds() // 300)
        buckets[min(k, 11)]["rx" if m["metric"] == "rx_bps" else "tx"].append(m["value"])
    traffic, dl, ul = [], 0, 0
    for i in range(12):
        b = buckets.get(i, {"rx": [], "tx": []})
        rx = sum(b["rx"]) / len(b["rx"]) * max(1, len(routers)) if b["rx"] else 0  # samples are per router; avg × routers
        tx = sum(b["tx"]) / len(b["tx"]) * max(1, len(routers)) if b["tx"] else 0
        t = timezone.localtime(since + timedelta(minutes=5 * (i + 1)))
        traffic.append({"time": f"{t:%H:%M}", "download_mbps": round(rx / 1e6, 2), "upload_mbps": round(tx / 1e6, 2)})
        dl += rx * 300 / 8
        ul += tx * 300 / 8
    avg = round(sum(x["download_mbps"] + x["upload_mbps"] for x in traffic) / 12, 2)

    # --- top users (day / week)
    def top(start):
        rows = defaultdict(lambda: {"bytes": 0, "package": "", "customer_id": None})
        for r in (UsageRecord.objects.filter(period_start__gte=start)
                  .values("subscription__customer__user__phone", "subscription__package__name", "subscription__customer_id")
                  .annotate(b=Sum("bytes_in") + Sum("bytes_out"))):
            k = r["subscription__customer__user__phone"] or "—"
            rows[k]["bytes"] += int(r["b"] or 0)
            rows[k]["package"] = r["subscription__package__name"]
            rows[k]["customer_id"] = rows[k]["customer_id"] or r["subscription__customer_id"]
        for r in (HotspotSession.objects.filter(started_at__gte=start).values("phone", "voucher__product__name")
                  .annotate(b=Sum("bytes_in") + Sum("bytes_out"))):
            k = r["phone"] or "Wi-Fi guest"
            rows[k]["bytes"] += int(r["b"] or 0)
            rows[k]["package"] = rows[k]["package"] or (r["voucher__product__name"] or "Wi-Fi")
        return [{"phone": k, "package": v["package"], "bytes": v["bytes"], "customer_id": v["customer_id"]} for k, v in sorted(rows.items(), key=lambda x: -x[1]["bytes"])[:5] if v["bytes"]]

    recent = [{"phone": p.phone or getattr(getattr(p.customer, "user", None), "phone", "") or "—", "amount": p.amount, "at": p.verified_at or p.created_at,
               "status": p.status, "method": p.get_method_display(), "customer_id": p.customer_id}
              for p in Payment.objects.filter(status="completed").select_related("customer__user").order_by("-created_at")[:5]]

    name = (user.first_name or user.email.split("@")[0]) if user else ""
    hour = timezone.localtime(now).hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    total_online = tiles["hotspot"]["online"] + tiles["pppoe"]["online"] + tiles["static"]["online"]
    note = (f"{len(offline_routers)} router{'s' if len(offline_routers) != 1 else ''} offline: {', '.join(offline_routers[:3])}. Worth a look."
            if offline_routers else "All routers are online. Keep up the good work.")
    return {
        "greeting": {"text": f"{greeting}, {name}.", "online_now": total_online, "note": note, "shift": "Day shift" if 6 <= hour < 18 else "Night shift"},
        "tiles": tiles, "routers": cards,
        "traffic": {"points": traffic, "avg_mbps": avg, "download_bytes": int(dl), "upload_bytes": int(ul)},
        "top_today": top(today), "top_week": top(today - timedelta(days=6)), "recent": recent, "checklist": checklist(),
    }


# ------------------------------------------------------------------------------------------------ yearly analytics
def _router_of_payment(p):
    if p.get("hotspot_purchase__location__router__name"):
        return p["hotspot_purchase__location__router__name"]
    return p.get("subscription__pppoe__router__name") or "Not linked to a router"


def analytics(year=None):
    """Jan–Dec: registered customers, earnings, data use; this week's data by weekday; data averages and revenue
    per router."""
    from apps.customers.models import Customer
    from apps.hotspot.models import HotspotSession
    from apps.network.models import Router, UsageRecord
    from apps.payments.models import Payment

    now = timezone.now()
    year = int(year or timezone.localtime(now).year)
    customers = dict(Customer.objects.filter(created_at__year=year).annotate(m=ExtractMonth("created_at")).values_list("m").annotate(n=Count("id")))
    earnings = dict(Payment.objects.filter(status="completed", created_at__year=year).annotate(m=ExtractMonth("created_at")).values_list("m").annotate(s=Sum("amount")))
    data = defaultdict(int)
    for m, b in UsageRecord.objects.filter(period_start__year=year).annotate(m=ExtractMonth("period_start")).values_list("m").annotate(b=Sum("bytes_in") + Sum("bytes_out")):
        data[m] += int(b or 0)
    for m, b in HotspotSession.objects.filter(started_at__year=year).annotate(m=ExtractMonth("started_at")).values_list("m").annotate(b=Sum("bytes_in") + Sum("bytes_out")):
        data[m] += int(b or 0)
    cumulative, run = [], Customer.objects.filter(created_at__year__lt=year).count()
    for i in range(1, 13):
        run += customers.get(i, 0)
        cumulative.append(run)
    months = [{"month": MONTHS[i - 1], "customers": customers.get(i, 0), "earnings": earnings.get(i) or Decimal(0), "data_bytes": data.get(i, 0),
               "cumulative_customers": cumulative[i - 1]} for i in range(1, 13)]
    # this week Mon–Sun
    today = _local_today()
    monday = today - timedelta(days=today.weekday())
    week = []
    for i in range(7):
        d0 = monday + timedelta(days=i)
        u = UsageRecord.objects.filter(period_start__gte=d0, period_start__lt=d0 + timedelta(days=1)).aggregate(b=Sum("bytes_in"), c=Sum("bytes_out"))
        h = HotspotSession.objects.filter(started_at__gte=d0, started_at__lt=d0 + timedelta(days=1)).aggregate(b=Sum("bytes_in"), c=Sum("bytes_out"))
        week.append({"day": f"{d0:%a}", "data_bytes": int(u["b"] or 0) + int(u["c"] or 0) + int(h["b"] or 0) + int(h["c"] or 0)})
    # per router: data averages and revenue
    per = []
    yest = today - timedelta(days=1)
    month_start = today.replace(day=1)
    pays = list(Payment.objects.filter(status="completed", created_at__year=year)
                .values("amount", "created_at", "hotspot_purchase__location__router__name", "subscription__pppoe__router__name"))
    rev = defaultdict(lambda: {"today": Decimal(0), "yesterday": Decimal(0), "month": Decimal(0), "year": Decimal(0)})
    for p in pays:
        r = rev[_router_of_payment(p)]
        r["year"] += p["amount"]
        if p["created_at"] >= month_start:
            r["month"] += p["amount"]
        if p["created_at"] >= today:
            r["today"] += p["amount"]
        elif p["created_at"] >= yest:
            r["yesterday"] += p["amount"]
    for r in Router.objects.filter(is_managed=True).order_by("name"):
        def used(start):
            u = UsageRecord.objects.filter(subscription__pppoe__router=r, period_start__gte=start).aggregate(b=Sum("bytes_in"), c=Sum("bytes_out"))
            h = HotspotSession.objects.filter(location__router=r, started_at__gte=start).aggregate(b=Sum("bytes_in"), c=Sum("bytes_out"))
            return int(u["b"] or 0) + int(u["c"] or 0) + int(h["b"] or 0) + int(h["c"] or 0)
        last30 = used(today - timedelta(days=29))
        last84 = used(today - timedelta(days=83))
        ytd = used(today.replace(month=1, day=1))
        months_so_far = timezone.localtime(now).month
        per.append({"router": r.name, "router_id": r.pk, "status": r.status, "daily_avg": last30 // 30, "weekly_avg": last84 // 12, "monthly_avg": ytd // months_so_far,
                    **{k: v for k, v in rev.get(r.name, rev.default_factory()).items()}})
    unlinked = rev.get("Not linked to a router")
    if unlinked and any(unlinked.values()):
        per.append({"router": "Not linked to a router", "status": "", "daily_avg": None, "weekly_avg": None, "monthly_avg": None, **unlinked})
    totals = {k: sum((x[k] for x in per), Decimal(0)) for k in ("today", "yesterday", "month", "year")}
    return {"year": year, "months": months, "week": week, "routers": per, "revenue_totals": totals}


# ------------------------------------------------------------------------------------------------ company progress
def company_progress(year=None):
    from apps.hotspot.models import HotspotPurchase, Voucher
    from apps.network.models import Router
    from apps.payments.models import Payment
    from apps.subscriptions.models import Subscription

    now = timezone.now()
    today = _local_today()
    a = analytics(year)

    def best(start):
        rows = defaultdict(lambda: {"sales": 0, "revenue": Decimal(0), "price": Decimal(0)})
        for p in (Payment.objects.filter(status="completed", created_at__gte=start).exclude(product=None)
                  .values("product__name", "product__price").annotate(n=Count("id"), s=Sum("amount"))):
            r = rows[p["product__name"]]
            r["sales"] += p["n"]
            r["revenue"] += p["s"] or 0
            r["price"] = p["product__price"]
        return [{"package": k, **v} for k, v in sorted(rows.items(), key=lambda x: -x[1]["sales"])[:10]]

    stock = list(Voucher.objects.filter(status="available", first_used_at__isnull=True, batch__isnull=False)
                 .filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))
                 .values("product__name").annotate(n=Count("id")).order_by("-n"))
    month_start = today.replace(day=1)
    per_router = []
    pays = Payment.objects.filter(created_at__gte=month_start)
    for r in Router.objects.filter(is_managed=True).order_by("name"):
        q = pays.filter(Q(hotspot_purchase__location__router=r) | Q(subscription__pppoe__router=r))
        total = q.count()
        done = q.filter(status="completed")
        per_router.append({"router": r.name, "transactions": total, "completed_percent": round(100 * done.count() / total, 1) if total else 0,
                           "amount": done.aggregate(s=Sum("amount"))["s"] or Decimal(0)})
    active = Subscription.objects.filter(status__in=("active", "grace"), package__category="internet")
    by_type = {"hotspot": Voucher.objects.filter(status="active", expires_at__gt=now).count(),
               "pppoe": active.filter(package__internet__service_type="pppoe").count(),
               "static": active.filter(package__internet__service_type="static").count()}
    total = sum(by_type.values()) or 1
    return {**a, "voucher_stock": [{"package": s["product__name"], "count": s["n"]} for s in stock],
            "best_day": best(today), "best_week": best(today - timedelta(days=6)), "best_month": best(month_start),
            "transactions_per_router": per_router,
            "by_service_type": [{"type": k, "count": v, "percent": round(100 * v / total, 1)} for k, v in by_type.items()]}
