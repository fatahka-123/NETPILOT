"""Dashboard extras and Company Progress: getting-started checklist, greeting, per-type online/offline/expired
tiles, live router cards, traffic in the last hour, top users (day/week), yearly analytics, data averages and
revenue per router, recent transactions, best sellers, voucher stock and users by service type."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, F, Min, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce, ExtractMonth, TruncDate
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
UNLINKED = "Not linked to a router"
PAID = ("completed", "partially_refunded", "refunded")


def _money(samples=True):
    """Money that really came in: every paid payment less what was handed back in cash or M-Pesa, dated the day it was
    confirmed. Paying with NetPilot credit isn't new money, and a refund given as credit stays in the business."""
    from apps.payments.models import Payment, Refund

    back = (Refund.objects.filter(payment=OuterRef("pk"), status="completed").exclude(method="wallet_credit")
            .order_by().values("payment").annotate(s=Sum("amount")).values("s"))
    qs = Payment.objects.filter(status__in=PAID).exclude(method="wallet")
    if not samples:
        qs = qs.exclude(_TEST_MONEY)
    return qs.order_by().annotate(
        got_at=Coalesce("verified_at", "created_at"),
        net=F("amount") - Coalesce(Subquery(back), Value(Decimal(0)), output_field=DecimalField(max_digits=12, decimal_places=2)))


_TEST_MONEY = Q(is_demo=True) | Q(environment__in=("demo", "sandbox"))


def _year(value):
    """The year asked for, kept between 2000 and this year (blank or junk = this year)."""
    from apps.core.numbers import to_int

    this = timezone.localtime(timezone.now()).year
    y = to_int(value, this)
    return y if 2000 <= y <= this else this


def _usage(samples=True):
    from apps.hotspot.models import HotspotSession
    from apps.network.models import UsageRecord

    home, wifi = UsageRecord.objects.order_by(), HotspotSession.objects.order_by()
    return (home, wifi) if samples else (home.filter(is_simulated=False), wifi.filter(is_demo=False))


BYTES = Sum(F("bytes_in") + F("bytes_out"))


def _averages(first, last30, last84, last365, today):
    """Daily / weekly / monthly averages over the days there is data for, so a router added last week isn't averaged
    over months it didn't exist."""
    if not first:
        return 0, 0, 0
    days = max(1, (today.date() - timezone.localtime(first).date()).days + 1)
    return (int(last30 / min(days, 30)), int(last84 / max(1, min(days, 84) / 7)), int(last365 / max(1, min(days, 365) * 12 / 365)))


def analytics(year=None, samples=True, show_money=True):
    """Jan–Dec: registered customers, earnings, data use; this week's data by weekday; data averages and revenue
    per router. ``samples=False`` leaves out demo customers, test payments and simulated usage; ``show_money=False``
    leaves every amount out (staff without access to financial reports)."""
    from apps.customers.models import Customer
    from apps.network.models import Router

    now = timezone.now()
    this_year = timezone.localtime(now).year
    year = _year(year)
    today = _local_today()
    people = Customer.objects.order_by()
    if not samples:
        people = people.filter(is_demo=False)
    money = _money(samples)
    home, wifi = _usage(samples)
    customers = dict(people.filter(created_at__year=year).annotate(m=ExtractMonth("created_at")).values_list("m").annotate(n=Count("id")))
    earnings = dict(money.filter(got_at__year=year).annotate(m=ExtractMonth("got_at")).values_list("m").annotate(s=Sum("net"))) if show_money else {}
    data = defaultdict(int)
    for qs, field in ((home, "period_start"), (wifi, "started_at")):
        for m, b in qs.filter(**{f"{field}__year": year}).annotate(m=ExtractMonth(field)).values_list("m").annotate(b=BYTES):
            data[m] += int(b or 0)
    run = people.filter(created_at__year__lt=year).count()
    last_month = 12 if year < this_year else today.month  # months that haven't happened yet have no total
    months = []
    for i in range(1, 13):
        run += customers.get(i, 0)
        row = {"month": MONTHS[i - 1], "customers": customers.get(i, 0), "data_bytes": data.get(i, 0),
               "cumulative_customers": run if i <= last_month else None, "future": i > last_month}
        if show_money:
            row["earnings"] = earnings.get(i) or Decimal(0)
        months.append(row)
    # this week Mon–Sun
    monday = today - timedelta(days=today.weekday())
    days = defaultdict(int)
    for qs, field in ((home, "period_start"), (wifi, "started_at")):
        for d, b in (qs.filter(**{f"{field}__gte": monday, f"{field}__lt": monday + timedelta(days=7)})
                     .annotate(d=TruncDate(field)).values_list("d").annotate(b=BYTES)):
            days[d] += int(b or 0)
    week = [{"day": f"{monday + timedelta(days=i):%a}", "data_bytes": days[(monday + timedelta(days=i)).date()]} for i in range(7)]
    # per router (matched by its id: two routers can share a name): data averages and revenue
    routers = Router.objects.filter(is_managed=True).order_by("name", "pk")
    if not samples:
        routers = routers.filter(is_demo=False)
    routers = list(routers)
    used = defaultdict(lambda: {"first": None, "d30": 0, "d84": 0, "d365": 0})
    for qs, field, link in ((home, "period_start", "subscription__pppoe__router"), (wifi, "started_at", "location__router")):
        spans = {f"d{n}": Sum(F("bytes_in") + F("bytes_out"), filter=Q(**{f"{field}__gte": today - timedelta(days=n - 1)})) for n in (30, 84, 365)}
        for r in qs.exclude(**{link: None}).values(link).annotate(first=Min(field), **spans):
            u = used[r[link]]
            u["first"] = min(filter(None, (u["first"], r["first"])))
            for k in spans:
                u[k] += int(r[k] or 0)
    rev, zero = {}, {"today": Decimal(0), "yesterday": Decimal(0), "month": Decimal(0), "year": Decimal(0)}
    if show_money:
        listed = {r.pk for r in routers}
        spans = {"today": Q(got_at__gte=today), "yesterday": Q(got_at__gte=today - timedelta(days=1), got_at__lt=today),
                 "month": Q(got_at__gte=today.replace(day=1)), "year": Q(got_at__year=year)}
        for r in (money.annotate(rid=Coalesce("hotspot_purchase__location__router", "subscription__pppoe__router"))
                  .values("rid").annotate(**{f"s_{k}": Sum("net", filter=q) for k, q in spans.items()})):
            row = rev.setdefault(r["rid"] if r["rid"] in listed else None, dict(zero))
            for k in spans:
                row[k] += r[f"s_{k}"] or 0
    per = []
    for r in routers:
        u = used[r.pk]
        d, w, m = _averages(u["first"], u["d30"], u["d84"], u["d365"], today)
        per.append({"router": r.name, "router_id": r.pk, "status": r.status, "daily_avg": d, "weekly_avg": w, "monthly_avg": m,
                    **(rev.get(r.pk, zero) if show_money else {})})
    if any(rev.get(None, {}).values()):
        per.append({"router": UNLINKED, "router_id": None, "status": "", "daily_avg": None, "weekly_avg": None, "monthly_avg": None, **rev[None]})
    totals = {k: sum((x[k] for x in per), Decimal(0)) for k in zero} if show_money else None
    return {"year": year, "is_this_year": year == this_year, "money_visible": show_money, "months": months, "week": week,
            "routers": per, "revenue_totals": totals}


# ------------------------------------------------------------------------------------------------ company progress
def _first_year():
    from apps.customers.models import Customer
    from apps.payments.models import Payment

    first = [d for d in (Customer.objects.aggregate(d=Min("created_at"))["d"], Payment.objects.aggregate(d=Min("created_at"))["d"]) if d]
    return timezone.localtime(min(first)).year if first else timezone.localtime(timezone.now()).year


def company_progress(year=None, samples=None, show_money=True):
    """``samples``: "show" / "hide" the demo customers and test payments that came with setup. Left blank they are
    hidden as soon as only real money counts (see core.live), so test sales never look like real income."""
    from apps.core.live import real_money_required
    from apps.customers.models import Customer
    from apps.hotspot.models import Voucher
    from apps.network.models import Router
    from apps.payments.models import Payment
    from apps.subscriptions.models import Subscription

    now = timezone.now()
    today = _local_today()
    keep = {"show": True, "hide": False}.get(samples, not real_money_required())
    a = analytics(year, samples=keep, show_money=show_money)
    money = _money(keep)

    def best(**when):
        rows = [{"package": p["product__name"], "sales": p["n"], **({"price": p["product__price"], "revenue": p["s"] or Decimal(0)} if show_money else {})}
                for p in (money.filter(**when).exclude(product=None).exclude(status="refunded")
                          .values("product", "product__name", "product__price").annotate(n=Count("id"), s=Sum("net")).order_by("-n", "-s", "product__name")[:10])]
        return rows

    def real(qs, **sample):
        return qs if keep else qs.exclude(**sample)

    stock = list(real(Voucher.objects.filter(status="available", first_used_at__isnull=True, batch__isnull=False), is_demo=True)
                 .filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))
                 .values("product__name").annotate(n=Count("id")).order_by("-n"))
    month_start = today.replace(day=1)
    tried = Payment.objects.filter(created_at__gte=month_start).exclude(method="wallet").order_by()
    if not keep:
        tried = tried.exclude(_TEST_MONEY)
    counts = {r["rid"]: r for r in tried.annotate(rid=Coalesce("hotspot_purchase__location__router", "subscription__pppoe__router"))
              .values("rid").annotate(n=Count("id"), done=Count("id", filter=Q(status__in=PAID)))}
    got = {r["router_id"]: r.get("month") for r in a["routers"]}
    per_router = []
    for r in real(Router.objects.filter(is_managed=True), is_demo=True).order_by("name", "pk"):
        c = counts.get(r.pk, {"n": 0, "done": 0})
        per_router.append({"router": r.name, "router_id": r.pk, "transactions": c["n"],
                           "completed_percent": round(100 * c["done"] / c["n"], 1) if c["n"] else None,
                           **({"amount": got.get(r.pk) or Decimal(0)} if show_money else {})})
    active = real(Subscription.objects.filter(status__in=("active", "grace"), package__category="internet"), customer__is_demo=True)
    by_type = {"hotspot": real(Voucher.objects.filter(status="active", expires_at__gt=now), is_demo=True).count(),
               "pppoe": active.filter(package__internet__service_type="pppoe").count(),
               "static": active.filter(package__internet__service_type="static").count()}
    total = sum(by_type.values()) or 1
    tests = Payment.objects.filter(status__in=PAID).filter(_TEST_MONEY).exclude(method="wallet").aggregate(n=Count("id"), s=Sum("amount"))
    sample = {"shown": keep, "customers": Customer.objects.filter(is_demo=True).count(), "payments": tests["n"],
              **({"amount": tests["s"] or Decimal(0)} if show_money else {})}
    return {**a, "years": list(range(timezone.localtime(now).year, _first_year() - 1, -1)), "samples": sample,
            "voucher_stock": [{"package": s["product__name"], "count": s["n"]} for s in stock],
            "best_day": best(got_at__gte=today), "best_week": best(got_at__gte=today - timedelta(days=6)), "best_month": best(got_at__gte=month_start),
            "best_year": best(got_at__year=a["year"]), "transactions_per_router": per_router,
            "by_service_type": [{"type": k, "count": v, "percent": round(100 * v / total, 1)} for k, v in by_type.items()]}
