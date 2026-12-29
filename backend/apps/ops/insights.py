"""Dashboard extras and Company Progress: getting-started checklist, greeting, per-type online/offline/expired
tiles, live router cards, traffic in the last hour, top users (day/week), yearly analytics, data averages and
revenue per router, recent transactions, best sellers, voucher stock and users by service type."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, F, Min, Q, Sum
from django.db.models.functions import Coalesce, ExtractMonth, TruncDate
from django.utils import timezone

from apps.payments.income import PAID, TEST_MONEY, can_see, money_in, sample_note, show_samples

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
    """The Dashboard's extra numbers. Sample customers, routers and payments are left out once only real money counts."""
    from apps.hotspot.models import HotspotSession, Voucher
    from apps.network.models import MetricSample, Router, UsageRecord
    from apps.payments.models import Payment
    from apps.subscriptions.models import Subscription

    from .services import online_logins

    now = timezone.now()
    today = _local_today()
    keep = show_samples()

    def real(qs, **sample):
        return qs if keep else qs.exclude(**sample)

    online = online_logins()
    routers = real(Router.objects.filter(is_managed=True), is_demo=True).order_by("name")
    if not keep:
        names = set(routers.values_list("name", flat=True))
        online = {k: v for k, v in online.items() if v.get("router") in names}
    if router_id:
        routers = routers.filter(pk=router_id)
    routers = list(routers)

    # --- per-type tiles
    subs = real(Subscription.objects.filter(package__category="internet"), customer__is_demo=True).select_related("package__internet", "pppoe")
    if router_id:
        subs = subs.filter(pppoe__router=router_id)
    tiles = {}
    for st in ("pppoe", "static"):
        s = subs.filter(package__internet__service_type=st)
        active = [x for x in s.filter(status__in=("active", "grace")) if getattr(x, "pppoe", None)]
        on = sum(1 for x in active if x.pppoe.username in online)
        tiles[st] = {"online": on, "offline": len(active) - on, "expired": s.filter(status__in=("expired", "suspended")).count()}
    hs = real(HotspotSession.objects.all(), is_demo=True)
    vs = real(Voucher.objects.all(), is_demo=True)
    if router_id:
        hs = hs.filter(location__router=router_id)
        vs = vs.filter(location__router=router_id)
    live = hs.filter(status="active", expires_at__gt=now)
    live_codes = set(live.exclude(voucher=None).values_list("voucher_id", flat=True))
    running_codes = vs.filter(status="active", expires_at__gt=now)
    tiles["hotspot"] = {"online": live.count(), "offline": running_codes.exclude(pk__in=live_codes).count(),
                        "expired": vs.filter(status="expired", expires_at__gte=now - timedelta(days=1)).count()}
    from apps.customers.models import Customer

    tiles["total_subscribers"] = real(Customer.objects.all(), is_demo=True).count()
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
    if not keep:
        samples = samples.filter(source_id__in=[r.pk for r in routers], is_simulated=False)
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
        for r in (real(UsageRecord.objects.filter(period_start__gte=start), is_simulated=True)
                  .values("subscription__customer__user__phone", "subscription__package__name", "subscription__customer_id")
                  .annotate(b=Sum("bytes_in") + Sum("bytes_out"))):
            k = r["subscription__customer__user__phone"] or "—"
            rows[k]["bytes"] += int(r["b"] or 0)
            rows[k]["package"] = r["subscription__package__name"]
            rows[k]["customer_id"] = rows[k]["customer_id"] or r["subscription__customer_id"]
        for r in (real(HotspotSession.objects.filter(started_at__gte=start), is_demo=True).values("phone", "voucher__product__name")
                  .annotate(b=Sum("bytes_in") + Sum("bytes_out"))):
            k = r["phone"] or "Wi-Fi guest"
            rows[k]["bytes"] += int(r["b"] or 0)
            rows[k]["package"] = rows[k]["package"] or (r["voucher__product__name"] or "Wi-Fi")
        return [{"phone": k, "package": v["package"], "bytes": v["bytes"], "customer_id": v["customer_id"]} for k, v in sorted(rows.items(), key=lambda x: -x[1]["bytes"])[:5] if v["bytes"]]

    recent = [{"phone": p.phone or getattr(getattr(p.customer, "user", None), "phone", "") or "—", "amount": p.amount, "at": p.verified_at or p.created_at,
               "status": p.status, "method": p.get_method_display(), "customer_id": p.customer_id}
              for p in Payment.objects.filter(status="completed").exclude(*([] if keep else [TEST_MONEY]))
              .select_related("customer__user").order_by("-created_at")[:5]] if user and user.has_code("payments.view") else []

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
        "samples": sample_note(keep, can_see(user)),
    }


# ------------------------------------------------------------------------------------------------ yearly analytics
UNLINKED = "Not linked to a router"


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


def analytics(year=None, samples=None, show_money=True):
    """Jan–Dec: registered customers, earnings, data use; this week's data by weekday; data averages and revenue
    per router. ``samples=False`` leaves out demo customers, test payments and simulated usage (the default once only
    real money counts); ``show_money=False``
    leaves every amount out (staff without access to financial reports)."""
    from apps.customers.models import Customer
    from apps.network.models import Router

    samples = show_samples() if samples is None else samples
    now = timezone.now()
    this_year = timezone.localtime(now).year
    year = _year(year)
    today = _local_today()
    people = Customer.objects.order_by()
    if not samples:
        people = people.filter(is_demo=False)
    money = money_in(samples)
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


GOALS = "company.goals"
MILESTONES = (500, 1000)


def goals():
    from apps.core.models import SystemSetting

    v = SystemSetting.get(GOALS, {}) or {}
    return {"customers": v.get("customers"), "sales": v.get("sales"), "milestones": v.get("milestones") or list(MILESTONES)}


def save_goals(data, by):
    """Monthly targets and customer milestones. Blank clears a target. Only the owner gets here (see the view)."""
    from rest_framework.exceptions import ValidationError

    from apps.core.audit import audit
    from apps.core.models import SystemSetting

    def whole(value, field, top):
        if value in (None, ""):
            return None
        try:
            n = int(str(value).replace(",", "").strip())
        except ValueError:
            raise ValidationError({field: "Enter a whole number."})
        if not 1 <= n <= top:
            raise ValidationError({field: f"Enter a number between 1 and {top:,}."})
        return n

    stones = data.get("milestones")
    if not isinstance(stones, (list, tuple)):
        stones = [x for x in str(stones or "").split(",") if x.strip()]
    stones = sorted({whole(x, "milestones", 1_000_000) for x in stones} - {None})[:5]
    before = goals()
    value = {"customers": whole(data.get("customers"), "customers", 100_000), "sales": whole(data.get("sales"), "sales", 1_000_000_000),
             "milestones": stones}
    SystemSetting.objects.update_or_create(key=GOALS, defaults={"value": value, "category": "general", "description": "Company progress targets"})
    audit("company.goals_changed", category="settings", actor=by, metadata={"before": before, "after": value})
    return goals()


def _change(now, before):
    return {"now": now, "before": before, "percent": round(float((now - before) / before * 100), 1) if before else None}


def _business(year, samples, show_money):
    """Targets for this month, how it compares with last month and last year, profit by month, and when the next
    customer milestones would be reached at the current pace."""
    from apps.customers.models import Customer
    from apps.payments.models import Expense

    now = timezone.localtime(timezone.now())
    today = _local_today()
    people = Customer.objects.order_by()
    costs = Expense.objects.order_by()
    if not samples:
        people, costs = people.filter(is_demo=False), costs.filter(is_demo=False)
    money = money_in(samples)

    def joined(a, b):
        return people.filter(created_at__gte=a, created_at__lt=b).count()

    def sales(a, b):
        return money.filter(got_at__gte=a, got_at__lt=b).aggregate(s=Sum("net"))["s"] or Decimal(0)

    def year_back(d):
        return d.replace(year=d.year - 1, day=28) if (d.month, d.day) == (2, 29) else d.replace(year=d.year - 1)

    month = today.replace(day=1)
    last_month = (month - timedelta(days=1)).replace(day=1)
    # Like with like: the 1st up to this moment, against the same days of last month (never past its end).
    spans = {"month": ((month, now), (last_month, min(last_month + (now - month), month))),
             "year": ((today.replace(month=1, day=1), now), (year_back(today.replace(month=1, day=1)), year_back(now)))}
    if year != now.year:
        start = today.replace(year=year, month=1, day=1)
        spans = {"year": ((start, start.replace(year=year + 1)), (start.replace(year=year - 1), start))}
    compare = {k: {"customers": _change(joined(*a), joined(*b)), **({"sales": _change(sales(*a), sales(*b))} if show_money else {})}
               for k, (a, b) in spans.items()}

    g = goals()
    targets = {"customers": {"target": g["customers"], "done": joined(month, now)}}
    if show_money:
        targets["sales"] = {"target": g["sales"], "done": sales(month, now)}
    out = {"compare": compare, "targets": targets, "milestones": _milestones(people, g["milestones"], now)}
    if show_money:
        got = dict(money.filter(got_at__year=year).annotate(m=ExtractMonth("got_at")).values_list("m").annotate(s=Sum("net")))
        spent = dict(costs.filter(expense_date__year=year).annotate(m=ExtractMonth("expense_date")).values_list("m").annotate(s=Sum("amount")))
        last = 12 if year < now.year else now.month
        rows = [{"month": MONTHS[m - 1], "sales": got.get(m) or Decimal(0), "expenses": spent.get(m) or Decimal(0),
                 "profit": (got.get(m) or Decimal(0)) - (spent.get(m) or Decimal(0)), "future": m > last} for m in range(1, 13)]
        out["profit"] = {"months": rows, "totals": {k: sum((r[k] for r in rows), Decimal(0)) for k in ("sales", "expenses", "profit")}}
    return out


def _milestones(people, stones, now):
    """Customers still to go, and the likely date at the pace of the last 90 days. With under a month of history or
    fewer than 5 new customers a date would be a guess, so none is given."""
    total = people.count()
    first = people.aggregate(d=Min("created_at"))["d"]
    since = max(first, now - timedelta(days=90)) if first else now
    days = (now - since).days
    new = people.filter(created_at__gte=since).count()
    pace = new / days if days >= 30 and new >= 5 else 0
    rows = []
    for n in stones:
        left = max(0, n - total)
        wait = left / pace if pace else None
        rows.append({"target": n, "left": left, "percent": round(min(100, 100 * total / n), 1), "reached": left == 0,
                     "date": (now + timedelta(days=round(wait))).date() if left and wait is not None and wait <= 3650 else None,
                     "far": bool(left and wait is not None and wait > 3650)})
    return {"total": total, "per_month": round(pace * 30, 1) if pace else None, "rows": rows}


def company_progress(year=None, samples=None, show_money=True):
    """``samples``: "show" / "hide" the demo customers and test payments that came with setup. Left blank they are
    hidden as soon as only real money counts (see core.live), so test sales never look like real income."""
    from apps.hotspot.models import Voucher
    from apps.network.models import Router
    from apps.payments.models import Payment
    from apps.subscriptions.models import Subscription

    now = timezone.now()
    today = _local_today()
    keep = {"show": True, "hide": False}.get(samples, show_samples())
    a = analytics(year, samples=keep, show_money=show_money)
    money = money_in(keep)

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
        tried = tried.exclude(TEST_MONEY)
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
    return {**a, "years": list(range(timezone.localtime(now).year, _first_year() - 1, -1)), "samples": sample_note(keep, show_money), **_business(a["year"], keep, show_money),
            "voucher_stock": [{"package": s["product__name"], "count": s["n"]} for s in stock],
            "best_day": best(got_at__gte=today), "best_week": best(got_at__gte=today - timedelta(days=6)), "best_month": best(got_at__gte=month_start),
            "best_year": best(got_at__year=a["year"]), "transactions_per_router": per_router,
            "by_service_type": [{"type": k, "count": v, "percent": round(100 * v / total, 1)} for k, v in by_type.items()]}
