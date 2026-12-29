"""Numbers for the dashboard and the report pages (income, users online, data use, best sellers)."""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth, TruncWeek
from django.utils import timezone

from apps.payments.income import can_see, money_in, sample_note, show_samples


def _payments(service=None, router=None):
    qs = money_in()
    if service == "hotspot":
        qs = qs.filter(purpose="hotspot")
    elif service in ("pppoe", "static"):
        qs = qs.filter(purpose__in=("subscription", "renewal", "topup", "upgrade"),
                       subscription__package__internet__service_type=service)
    if router:
        qs = qs.filter(Q(hotspot_purchase__location__router=router) | Q(subscription__pppoe__router=router))
    return qs


def refresh_online(router_id=None):
    """Ask the routers who is connected right now (PPPoE/Static) and update the Wi-Fi sessions, so the online
    counts are current instead of waiting for the next automatic check."""
    from apps.network.models import Router
    from apps.network.monitoring import poll_router

    routers = Router.objects.filter(is_managed=True)
    if router_id:
        routers = routers.filter(pk=router_id)
    checked, failed, waiting = 0, [], 0
    for r in routers:
        try:
            poll_router(r)
            checked += 1
            if r.management == "agent":
                waiting += 1
        except Exception as exc:  # noqa: BLE001 — one router down never stops the others
            failed.append({"router": r.name, "error": str(exc)[:120]})
    try:
        from apps.hotspot.services import sync_usage

        sync_usage()
    except Exception:  # noqa: BLE001
        pass
    return {"checked": checked, "failed": failed, "via_agent": waiting}


def dashboard(router_id=None, user=None):
    """The Dashboard. Sample data is left out once only real money counts; amounts only for staff with finance.view."""
    from apps.hotspot.models import HotspotSession
    from apps.network.models import Router
    from apps.payments.models import Payment
    from apps.subscriptions.models import Subscription

    now = timezone.now()
    today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    month = today.replace(day=1)
    pays = _payments(router=router_id)
    keep = show_samples()

    def real(qs, **sample):
        return qs if keep else qs.exclude(**sample)

    subs = real(Subscription.objects.filter(package__category="internet"), customer__is_demo=True)
    if router_id:
        subs = subs.filter(pppoe__router=router_id)
    sessions = real(HotspotSession.objects.filter(status="active", expires_at__gt=now), is_demo=True)
    if router_id:
        sessions = sessions.filter(location__router=router_id)

    from .services import online_logins

    online = online_logins()
    shown = real(Router.objects.filter(is_managed=True), is_demo=True).order_by("name")
    if not keep:
        real_names = set(shown.values_list("name", flat=True))
        online = {k: v for k, v in online.items() if v["router"] in real_names}
    pppoe_names = set(subs.filter(package__internet__service_type="pppoe").values_list("pppoe__username", flat=True))
    static_names = set(subs.filter(package__internet__service_type="static").values_list("pppoe__username", flat=True))
    if router_id:
        rname = Router.objects.filter(pk=router_id).values_list("name", flat=True).first()
        online = {k: v for k, v in online.items() if v["router"] == rname}
    pppoe_online = len([n for n in online if n in pppoe_names])
    static_online = len([n for n in online if n in static_names])
    hotspot_online = sessions.count()

    routers = []
    for r in shown:
        r_online = len([1 for v in online.values() if v["router"] == r.name]) + \
            HotspotSession.objects.filter(status="active", expires_at__gt=now, location__router=r).count()
        r_active = Subscription.objects.filter(pppoe__router=r, status__in=("active", "grace")).count()
        routers.append({"id": r.id, "name": r.name, "status": r.status, "online": r_online, "active": r_active,
                        "last_seen_at": r.last_seen_at, "cpu": r.cpu_load, "uptime_seconds": r.uptime_seconds,
                        "auto_reboot_at": r.auto_reboot_at})

    # Data use (home plans from accounting + Wi-Fi sessions)
    def usage_since(start):
        from apps.network.models import UsageRecord

        u = real(UsageRecord.objects.filter(period_start__gte=start), is_simulated=True)
        if router_id:
            u = u.filter(subscription__pppoe__router=router_id)
        a = u.aggregate(d=Sum("bytes_in"), up=Sum("bytes_out"))
        h = real(HotspotSession.objects.filter(started_at__gte=start), is_demo=True)
        if router_id:
            h = h.filter(location__router=router_id)
        b = h.aggregate(d=Sum("bytes_in"), up=Sum("bytes_out"))
        down = (a["d"] or 0) + (b["up"] or 0)  # the router's "out" is the guest's download
        up = (a["up"] or 0) + (b["d"] or 0)
        return {"download": int(down), "upload": int(up), "total": int(down + up)}

    def daily_series(days):
        from apps.network.models import UsageRecord

        start = today - timedelta(days=days - 1)
        rows = {}
        u = real(UsageRecord.objects.filter(period_start__gte=start), is_simulated=True)
        if router_id:
            u = u.filter(subscription__pppoe__router=router_id)
        for r in u.annotate(d=TruncDate("period_start")).values("d").annotate(down=Sum("bytes_in"), up=Sum("bytes_out")):
            x = rows.setdefault(str(r["d"]), [0, 0])
            x[0] += int(r["down"] or 0)
            x[1] += int(r["up"] or 0)
        h = real(HotspotSession.objects.filter(started_at__gte=start), is_demo=True)
        if router_id:
            h = h.filter(location__router=router_id)
        for r in h.annotate(d=TruncDate("started_at")).values("d").annotate(a=Sum("bytes_in"), b=Sum("bytes_out")):
            x = rows.setdefault(str(r["d"]), [0, 0])
            x[0] += int(r["b"] or 0)  # the router's "out" is the guest's download
            x[1] += int(r["a"] or 0)
        out = []
        for i in range(days):
            day = str((start + timedelta(days=i)).date())
            down, up = rows.get(day, [0, 0])
            out.append({"date": day, "download": down, "upload": up, "bytes": down + up})
        return out

    def totals(series):
        down = sum(x["download"] for x in series)
        up = sum(x["upload"] for x in series)
        return {"download": down, "upload": up, "total": down + up}

    sold = pays.filter(got_at__gte=month).exclude(status="refunded")
    best = [{"package": b["product__name"], "price": b["product__price"], "sales": b["n"], "revenue": b["s"]}
            for b in sold.filter(purpose="hotspot").exclude(product=None).values("product__name", "product__price")
            .annotate(n=Count("id"), s=Sum("net")).order_by("-s")[:10]]
    best += [{"package": b["subscription__package__name"], "price": b["amount"], "sales": b["n"], "revenue": b["s"]}
             for b in sold.filter(purpose__in=("subscription", "renewal")).exclude(subscription__package=None)
             .values("subscription__package__name", "amount").annotate(n=Count("id"), s=Sum("net")).order_by("-s")[:10]]
    best.sort(key=lambda r: r["revenue"] or 0, reverse=True)

    top = []
    for s in (real(HotspotSession.objects.filter(started_at__gte=today), is_demo=True).values("phone", "voucher__code")
              .annotate(dl=Sum("bytes_out"), ul=Sum("bytes_in")).order_by("-dl")[:5]):
        top.append({"username": s["phone"] or s["voucher__code"] or "Wi-Fi guest", "download": int(s["dl"] or 0), "type": "hotspot"})
    from apps.network.models import UsageRecord

    for u in (real(UsageRecord.objects.filter(period_start__gte=today), is_simulated=True).values("subscription__pppoe__username")
              .annotate(dl=Sum("bytes_in")).order_by("-dl")[:5]):
        top.append({"username": u["subscription__pppoe__username"] or "—", "download": int(u["dl"] or 0), "type": "home"})
    top = sorted(top, key=lambda r: r["download"], reverse=True)[:5]

    from apps.payments.mpesa_config import active_environment

    see = user is None or can_see(user)
    if not see:
        best = [{"package": b["package"], "sales": b["sales"]} for b in best]
    recent = Payment.objects.filter(method="mpesa_stk", created_at__gte=now - timedelta(hours=2))
    ok = recent.filter(status="completed").count()
    bad = recent.filter(status__in=("failed", "timeout")).count()
    mpesa = {"environment": active_environment(), "recent_ok": ok, "recent_failed": bad,
             "healthy": not (bad >= 3 and ok == 0)}

    return {
        "money_visible": see, "samples": sample_note(keep, see),
        **({"income_today": pays.filter(got_at__gte=today).aggregate(s=Sum("net"))["s"] or Decimal(0),
            "income_month": pays.filter(got_at__gte=month).aggregate(s=Sum("net"))["s"] or Decimal(0)} if see else {}),
        "active": subs.filter(status__in=("active", "grace")).count(),
        "expired": subs.filter(status__in=("expired", "suspended")).count(),
        "total_users": subs.values("customer").distinct().count(),
        "hotspot_online": hotspot_online, "pppoe_online": pppoe_online, "static_online": static_online,
        "total_online": hotspot_online + pppoe_online + static_online,
        "routers": routers, "routers_online": len([r for r in routers if r["status"] == "online"]),
        "routers_offline": len([r for r in routers if r["status"] != "online"]),
        "mpesa": mpesa,
        "usage_today": usage_since(today), "usage_week": (week := daily_series(7)), "usage_month": (mon := daily_series(30)),
        "usage_week_total": totals(week), "usage_month_total": totals(mon),
        "best_sellers": best[:10], "top_users": top,
        "at": now,
    }


def data_usage(period="daily", router=None, service=None, order="highest", q=""):
    """Per-user data use for today / this week (since Monday) / this month.

    Home customers: the usage readings taken in the period. Wi-Fi: every sign-in that was active during the period
    (one row per code). Routers report a Wi-Fi sign-in's running total, so a sign-in that began before the period
    counts all of its data."""
    from django.db.models import Q

    from apps.accounts.validators import phone_search_part
    from apps.hotspot.models import HotspotSession
    from apps.network.models import UsageRecord

    now = timezone.localtime()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "weekly":
        start -= timedelta(days=start.weekday())
    elif period == "monthly":
        start = start.replace(day=1)
    rows = []
    if service in (None, "", "pppoe", "static"):
        u = UsageRecord.objects.filter(period_start__gte=start)
        if router:
            u = u.filter(subscription__pppoe__router=router)
        if service:
            u = u.filter(subscription__package__internet__service_type=service)
        for r in (u.values("subscription", "subscription__customer_id", "subscription__pppoe__username", "subscription__customer__user__first_name",
                           "subscription__customer__user__last_name", "subscription__customer__user__phone", "subscription__pppoe__router__name",
                           "subscription__package__name", "subscription__package__internet__service_type", "subscription__status")
                  .annotate(dl=Sum("bytes_in"), ul=Sum("bytes_out"))):
            rows.append({"username": r["subscription__pppoe__username"] or f"plan {r['subscription']}", "kind": "plan",
                         "customer_id": r["subscription__customer_id"],
                         "name": f"{r['subscription__customer__user__first_name'] or ''} {r['subscription__customer__user__last_name'] or ''}".strip(),
                         "phone": r["subscription__customer__user__phone"] or "",
                         "router": r["subscription__pppoe__router__name"] or "", "type": r["subscription__package__internet__service_type"] or "pppoe",
                         "plan": r["subscription__package__name"], "status": r["subscription__status"],
                         "download": int(r["dl"] or 0), "upload": int(r["ul"] or 0)})
    if service in (None, "", "hotspot"):
        # Active at any time in the period (a code that started yesterday and is used today counts today).
        h = HotspotSession.objects.filter(Q(started_at__gte=start) | Q(ended_at__gte=start) | Q(status="active", expires_at__gte=start))
        if router:
            h = h.filter(location__router=router)
        groups = {}
        for x in h.select_related("voucher__product", "location__router"):
            key = x.voucher_id or f"free:{x.phone or x.mac_address}"
            g = groups.setdefault(key, {"username": x.voucher.code if x.voucher else "free time", "kind": "wifi", "customer_id": None,
                                        "name": "", "phone": x.phone or (x.voucher.phone if x.voucher else "") or "",
                                        "router": getattr(x.location.router, "name", "") or x.location.name, "type": "hotspot",
                                        "plan": x.voucher.product.name if x.voucher else "Free time", "status": "",
                                        "download": 0, "upload": 0, "devices": set()})
            g["download"] += int(x.bytes_out or 0)  # MikroTik counts from the router's side: bytes-out = sent to the phone
            g["upload"] += int(x.bytes_in or 0)
            if x.mac_address:
                g["devices"].add(x.mac_address)
            if x.status == "active":
                g["status"] = "online"
        for g in groups.values():
            g["devices"] = len(g["devices"])
            g["status"] = g["status"] or "offline"
            rows.append(g)
    for r in rows:
        r["total"] = r["download"] + r["upload"]
    if q:
        needle, ph = q.lower().strip(), phone_search_part(q)
        rows = [r for r in rows if needle in f"{r['username']} {r['name']} {r['phone']} {r['plan']}".lower() or (ph and ph in (r["phone"] or ""))]
    key = {"highest": lambda r: -r["total"], "lowest": lambda r: r["total"], "downloaders": lambda r: -r["download"],
           "uploaders": lambda r: -r["upload"], "username": lambda r: r["username"]}.get(order, lambda r: -r["total"])
    rows.sort(key=key)
    return {"period": period, "since": start, "until": now, "results": rows[:2000], "count": len(rows),
            "totals": {"download": sum(r["download"] for r in rows), "upload": sum(r["upload"] for r in rows),
                       "users": len(rows), "home": sum(1 for r in rows if r["kind"] == "plan"), "wifi": sum(1 for r in rows if r["kind"] == "wifi")}}


def income_overview(granularity="daily", service=None, router=None):
    trunc = {"daily": TruncDate, "weekly": TruncWeek, "monthly": TruncMonth}.get(granularity, TruncDate)
    span = {"daily": 30, "weekly": 7 * 16, "monthly": 365}.get(granularity, 30)
    since = timezone.now() - timedelta(days=span)
    rows = list(_payments(service, router).filter(got_at__gte=since).annotate(p=trunc("got_at")).values("p")
                .annotate(income=Sum("net"), count=Count("id")).order_by("p"))
    avg = (sum((r["income"] for r in rows), Decimal(0)) / len(rows)) if rows else Decimal(0)
    best = max((r["income"] for r in rows), default=Decimal(0)) or Decimal(1)
    return {"granularity": granularity, "average": avg, "results": [
        {"period": str(r["p"])[:10], "income": r["income"], "count": r["count"], "progress": float(r["income"] / best * 100),
         "vs_average": float((r["income"] - avg) / avg * 100) if avg else 0.0} for r in rows]}


def by_period(start, end, service=None, router=None):
    qs = _payments(service, router).filter(got_at__gte=start, got_at__lt=end).select_related(
        "customer__user", "subscription__package", "hotspot_purchase__product")
    rows = [{"date": p.got_at, "reference": p.reference, "receipt": p.mpesa_receipt or "", "amount": p.net,
             "purpose": p.get_purpose_display(), "method": p.get_method_display() if hasattr(p, "get_method_display") else p.method,
             "who": str(p.customer or p.phone or ""),
             "plan": getattr(getattr(p.subscription, "package", None), "name", "") or getattr(getattr(p.hotspot_purchase, "product", None), "name", "")}
            for p in qs.order_by("-got_at")[:5000]]
    by_method = {}
    for r in rows:
        by_method[r["method"]] = by_method.get(r["method"], Decimal(0)) + r["amount"]
    return {"total": sum((r["amount"] for r in rows), Decimal(0)), "count": len(rows), "by_method": by_method, "results": rows}


def activations(days=30):
    from apps.hotspot.models import Voucher
    from apps.subscriptions.models import SubscriptionEvent

    since = timezone.now() - timedelta(days=days)
    out = []
    for e in (SubscriptionEvent.objects.filter(event__in=("activated", "extended", "outage_credit", "renewed"), created_at__gte=since)
              .select_related("subscription__customer", "subscription__package", "actor").order_by("-created_at")[:1000]):
        out.append({"date": e.created_at, "who": str(e.subscription.customer), "plan": e.subscription.package.name,
                    "type": "home", "how": e.event.replace("_", " "), "by": str(e.actor or "automatic"),
                    "expires_at": e.subscription.expires_at, "price": e.subscription.package.price})
    for v in Voucher.objects.filter(first_used_at__gte=since).select_related("product", "batch").order_by("-first_used_at")[:1000]:
        out.append({"date": v.first_used_at, "who": v.phone or v.code, "plan": v.product.name, "type": "hotspot",
                    "how": "printed code" if v.batch_id else ("free time" if not v.phone else "M-Pesa"), "by": "guest",
                    "expires_at": v.expires_at, "price": v.product.price})
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


def transactions_graph():
    now = timezone.localtime()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    yday = today - timedelta(days=1)
    pays = money_in()
    t = pays.filter(got_at__gte=today).aggregate(s=Sum("net"), n=Count("id"))
    y = pays.filter(got_at__gte=yday, got_at__lt=today).aggregate(s=Sum("net"), n=Count("id"))
    hourly = [0] * 24
    for p in pays.filter(got_at__gte=today):
        hourly[timezone.localtime(p.got_at).hour] += float(p.net)
    by_method = list(pays.filter(got_at__gte=today - timedelta(days=30)).values("method").annotate(s=Sum("net"), n=Count("id")))
    by_purpose = list(pays.filter(got_at__gte=today - timedelta(days=30)).values("purpose").annotate(s=Sum("net"), n=Count("id")))
    return {"today": t["s"] or 0, "today_count": t["n"], "yesterday": y["s"] or 0, "yesterday_count": y["n"],
            "change_percent": float(((t["s"] or 0) - (y["s"] or 0)) / (y["s"] or 1) * 100) if y["s"] else None,
            "hourly": hourly, "by_method": by_method, "by_purpose": by_purpose, "last_30": income_overview("daily")["results"]}


def stk_status():
    from apps.payments.models import Payment, PaymentCallback
    from apps.payments.mpesa_config import active_environment

    now = timezone.now()
    since = now - timedelta(hours=24)
    stk = Payment.objects.filter(method="mpesa_stk", created_at__gte=since)
    counts = dict(stk.values_list("status").annotate(n=Count("id")))
    reasons = list(stk.filter(status__in=("failed", "cancelled", "timeout")).values("result_description")
                   .annotate(n=Count("id")).order_by("-n")[:8])
    heard = PaymentCallback.objects.filter(kind="stk", received_at__gte=since).count()
    total = sum(counts.values())
    ok = counts.get("completed", 0)
    return {"environment": active_environment(), "last_24h": counts, "total": total, "success_rate": round(ok / total * 100, 1) if total else None,
            "confirmations_heard": heard, "top_failures": reasons,
            "verdict": ("No prompts sent in the last 24 hours" if not total else
                        "Working" if ok and (ok / total) > 0.5 else "Many prompts failing — check M-Pesa settings or use the backup phone")}
