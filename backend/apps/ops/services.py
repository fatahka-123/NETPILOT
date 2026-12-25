"""Business rules for the operations tools. Anything that could give internet away (device passes, compensation, bulk
expiry changes, imports, loyalty rewards) is either paid for, limited to the owner, or recorded with a reason — and
the paid-access audit still checks every running plan."""
import hashlib
import logging
import re
import secrets
from datetime import datetime, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

from .models import (AgentFloatEntry, BlockedBuyer, BulkChange, CompensationRun, DeviceBinding, ForwardedPayment,
                     LoyaltyAccount, MessageJob, RouterConfigBackup, SalaryPayment, ShopSale, SmsForwarder, StockMovement,
                     VoucherAgent)

logger = logging.getLogger("netpilot.ops")
OWNER_ROLES = ("super_admin", "isp_owner")


def is_owner(user):
    return getattr(user, "role", "") in OWNER_ROLES


def _norm_mac(mac):
    m = "".join(ch for ch in str(mac or "").upper() if ch in "0123456789ABCDEF")
    return ":".join(m[i:i + 2] for i in range(0, 12, 2)) if len(m) == 12 else ""


def _norm_phone(phone):
    from apps.accounts.validators import normalize_ke_phone

    try:
        return normalize_ke_phone(phone) if phone else ""
    except Exception:  # noqa: BLE001
        return str(phone or "")


def seq(model, prefix):
    n = model.objects.count() + 1
    while True:
        number = f"{prefix}{timezone.now():%y%m}{n:04d}"
        if not model.objects.filter(number=number).exists():
            return number
        n += 1


# ------------------------------------------------------------------------------------------------ block list
def blocked(phone=None, mac=None):
    q = Q(pk__in=[])
    if phone:
        q |= Q(kind="phone", value=_norm_phone(phone))
    if mac and _norm_mac(mac):
        q |= Q(kind="mac", value=_norm_mac(mac))
    return BlockedBuyer.objects.filter(q).first()


def refuse_if_blocked(phone=None, mac=None):
    b = blocked(phone, mac)
    if b:
        raise PermissionDenied("This number or device can't buy Wi-Fi here. Please contact us.")


def clean_block(kind, value):
    return _norm_phone(value) if kind == "phone" else _norm_mac(value)


# ------------------------------------------------------------------------------------------------ voucher agents
@transaction.atomic
def agent_float(agent, kind, amount, by, reference="", note="", batch=None):
    agent = VoucherAgent.objects.select_for_update().get(pk=agent.pk)
    agent.float_balance = Decimal(agent.float_balance) + Decimal(amount)
    if agent.float_balance < 0:
        raise ValidationError("Not enough float for this.")
    agent.save(update_fields=["float_balance", "updated_at"])
    e = AgentFloatEntry.objects.create(agent=agent, kind=kind, amount=amount, balance_after=agent.float_balance,
                                       reference=reference[:60], note=note[:255], batch=batch, by=by)
    audit(f"ops.agent_float_{kind}", category="payment", target=agent, actor=by,
          metadata={"amount": str(amount), "reference": reference, "balance": str(agent.float_balance)})
    return e


def topup_agent(agent, amount, reference, by):
    """Money the agent paid you (cash or M-Pesa code). Only finance/owner may record it."""
    if not by.has_code("finance.vouchers"):
        raise PermissionDenied("Only finance or the owner can record float paid in.")
    amount = Decimal(str(amount or 0))
    if amount <= 0 or not str(reference or "").strip():
        raise ValidationError("Enter the amount and the M-Pesa code or receipt number.")
    return agent_float(agent, "topup", amount, by, reference=reference, note="Float paid in")


def agent_generate(agent, product, quantity, by, location=None, valid_days=90):
    """The agent takes codes paid from their float (price less commission). Paid for, so they work at once."""
    from apps.hotspot.models import VoucherBatch
    from apps.hotspot.services import generate_batch

    if not agent.is_active:
        raise ValidationError("This agent is switched off.")
    if product.category != "hotspot":
        raise ValidationError("Agents can only take Wi-Fi codes.")
    quantity = int(quantity or 0)
    if not 1 <= quantity <= 1000:
        raise ValidationError("Choose 1–1000 codes.")
    cost = (Decimal(product.price) * quantity * (1 - Decimal(agent.commission_percent) / 100)).quantize(Decimal("0.01"))
    with transaction.atomic():
        if VoucherAgent.objects.select_for_update().get(pk=agent.pk).float_balance < cost:
            raise ValidationError(f"Float too low: these codes cost KES {cost:,.2f} after commission.")
        batch = generate_batch(product, quantity, None, location or agent.location, valid_days,
                               f"{agent.name}: {product.name} ×{quantity}")
        VoucherBatch.objects.filter(pk=batch.pk).update(agent=agent, created_by=by, approved_by=by, approved_at=timezone.now())
        agent_float(agent, "codes", -cost, by, note=f"{quantity} × {product.name}", batch=batch)
    batch.refresh_from_db()
    return batch


def agent_report(agent=None, since=None):
    from apps.hotspot.models import Voucher

    qs = Voucher.objects.filter(batch__agent__isnull=False).select_related("batch__agent", "product")
    if agent:
        qs = qs.filter(batch__agent=agent)
    if since:
        qs = qs.filter(created_at__gte=since)
    rows = {}
    for v in qs:
        a = v.batch.agent
        r = rows.setdefault(a.pk, {"agent": a.name, "agent_id": a.pk, "issued": 0, "sold": 0, "face_value": Decimal(0),
                                   "sold_value": Decimal(0), "commission_percent": a.commission_percent,
                                   "float_balance": a.float_balance})
        r["issued"] += 1
        r["face_value"] += v.product.price
        if v.first_used_at:
            r["sold"] += 1
            r["sold_value"] += v.product.price
    for r in rows.values():
        r["commission_earned"] = (r["face_value"] * Decimal(r["commission_percent"]) / 100).quantize(Decimal("0.01"))
    return list(rows.values())


def agent_sales(by, agent=None, status="", date_kind="issued", start=None, end=None, product=None, batch=None, q=""):
    """Every agent code: who it was issued to, when, whether it sold (someone signed in with it) and to whom."""
    from apps.hotspot.models import HotspotSession, Voucher

    from .models import VoucherAgent

    qs = Voucher.objects.filter(batch__agent__isnull=False).select_related("batch__agent", "batch__created_by", "product", "location__router", "batch")
    if agent:
        qs = qs.filter(batch__agent=agent)
    if status == "sold":
        qs = qs.filter(first_used_at__isnull=False)
    elif status == "unsold":
        qs = qs.filter(first_used_at__isnull=True)
    field = "first_used_at" if date_kind == "sold" else "created_at"
    if start:
        qs = qs.filter(**{f"{field}__date__gte": start})
    if end:
        qs = qs.filter(**{f"{field}__date__lte": end})
    if product:
        qs = qs.filter(product=product)
    if batch:
        qs = qs.filter(batch=batch)
    if q:
        qs = qs.filter(Q(code__icontains=q) | Q(phone__icontains=q) | Q(batch__agent__name__icontains=q))
    qs = list(qs.order_by("-created_at")[:5000])
    first_session = {}
    for h in HotspotSession.objects.filter(voucher__in=[v.id for v in qs]).order_by("started_at").values("voucher_id", "phone", "mac_address"):
        first_session.setdefault(h["voucher_id"], h)
    rows, issued_v, sold_v, unsold_v, spent, commission = [], Decimal(0), Decimal(0), Decimal(0), Decimal(0), Decimal(0)
    for v in qs:
        a = v.batch.agent
        price = Decimal(v.product.price)
        pct = Decimal(a.commission_percent or 0)
        issued_v += price
        spent += price * (100 - pct) / 100
        commission += price * pct / 100
        sold = bool(v.first_used_at)
        if sold:
            sold_v += price
        else:
            unsold_v += price
        s = first_session.get(v.id) or {}
        rows.append({"id": v.id, "agent": a.name, "agent_id": a.id, "code": v.code, "plan": v.product.name, "price": price,
                     "status": "sold" if sold else ("expired" if v.status == "expired" else "unsold"),
                     "customer": v.phone or s.get("phone") or s.get("mac_address") or "", "issued_at": v.created_at, "sold_at": v.first_used_at,
                     "router": str(getattr(getattr(v.location, "router", None), "name", "") or (v.location.name if v.location else "Any")),
                     "batch": v.batch.name, "batch_id": v.batch_id,
                     "issued_by": (v.batch.created_by.get_full_name() or v.batch.created_by.email) if v.batch.created_by else ""})
    agents = VoucherAgent.objects.filter(pk=agent) if agent else VoucherAgent.objects.all()
    float_balance = sum((Decimal(x.float_balance) for x in agents), Decimal(0))
    n_sold = sum(1 for r in rows if r["status"] == "sold")
    return {"tiles": {"issued": len(rows), "issued_value": issued_v, "sold": n_sold, "sold_value": sold_v, "unsold": len(rows) - n_sold,
                      "unsold_value": unsold_v, "float_balance": float_balance, "float_spent": spent.quantize(Decimal("0.01")),
                      "commission": commission.quantize(Decimal("0.01"))},
            "results": rows,
            "batches": sorted({(r["batch_id"], r["batch"]) for r in rows}, key=lambda x: -x[0])}


# ------------------------------------------------------------------------------------------------ device passes
def start_binding(binding, by=None):
    from apps.network import mikrotik

    if binding.status == "active":
        return binding
    now = timezone.now()
    binding.status, binding.starts_at = "active", now
    binding.expires_at = now + timedelta(minutes=binding.product.service_minutes or 1440)
    binding.save(update_fields=["status", "starts_at", "expires_at", "updated_at"])
    router = binding.location.router
    if router:
        try:
            mikrotik.call(router, "add_ip_binding", binding.mac_address,
                          f"NetPilot device pass {binding.pk} until {timezone.localtime(binding.expires_at):%d %b %H:%M}")
            binding.on_router = True
            binding.save(update_fields=["on_router", "updated_at"])
        except Exception as exc:  # noqa: BLE001 — retried by expire_bindings/sync
            logger.warning("device pass %s not on router yet: %s", binding.pk, exc)
    audit("ops.device_pass_started", category="network", target=binding, actor=by,
          metadata={"mac": binding.mac_address, "until": binding.expires_at.isoformat()})
    if binding.phone:
        from apps.notifications.providers import send_sms

        try:
            send_sms(binding.phone, f"NetPilot: {binding.name or 'your device'} ({binding.mac_address}) is connected until "
                                    f"{timezone.localtime(binding.expires_at):%d %b %H:%M}.")
        except Exception:  # noqa: BLE001
            pass
    return binding


def sync_bindings():
    """Every few minutes: put paid passes on routers that missed them, take ended passes off."""
    from apps.network import mikrotik

    now = timezone.now()
    out = {"added": 0, "removed": 0}
    for b in DeviceBinding.objects.filter(status="active", on_router=False, expires_at__gt=now).select_related("location__router"):
        if b.location.router:
            try:
                mikrotik.call(b.location.router, "add_ip_binding", b.mac_address, f"NetPilot device pass {b.pk}")
                b.on_router = True
                b.save(update_fields=["on_router", "updated_at"])
                out["added"] += 1
            except Exception:  # noqa: BLE001
                pass
    for b in DeviceBinding.objects.filter(status="active", expires_at__lte=now).select_related("location__router"):
        if b.location.router:
            try:
                mikrotik.call(b.location.router, "remove_ip_binding", b.mac_address)
            except Exception:  # noqa: BLE001 — try again next run; audit flags it meanwhile
                continue
        b.status, b.on_router = "expired", False
        b.save(update_fields=["status", "on_router", "updated_at"])
        out["removed"] += 1
    # Passes ended or cancelled while their router was unreachable: keep trying until the router confirms, so an
    # ended pass can never keep a device online for free.
    for b in DeviceBinding.objects.filter(status__in=("expired", "removed"), on_router=True).select_related("location__router"):
        if not b.location.router:
            continue
        try:
            mikrotik.call(b.location.router, "remove_ip_binding", b.mac_address)
        except Exception:  # noqa: BLE001
            continue
        b.on_router = False
        b.save(update_fields=["on_router", "updated_at"])
        out["removed"] += 1
    return out


def remove_binding(binding, by):
    from apps.network import mikrotik

    still_on = False
    if binding.location.router:
        try:
            mikrotik.call(binding.location.router, "remove_ip_binding", binding.mac_address)
        except Exception:  # noqa: BLE001 — router unreachable: sync_bindings keeps trying (on_router stays True)
            still_on = bool(binding.on_router)
    binding.status, binding.on_router = "removed", still_on
    binding.save(update_fields=["status", "on_router", "updated_at"])
    audit("ops.device_pass_removed", category="network", target=binding, actor=by)
    return binding


def allowed_binding_macs(router):
    return set(DeviceBinding.objects.filter(location__router=router, status="active", expires_at__gt=timezone.now())
               .values_list("mac_address", flat=True))


# ------------------------------------------------------------------------------------------------ payments hook
def on_payment_completed(pay):
    """Called once a payment is confirmed real and paid: start device passes, close shop sales, add loyalty points."""
    for b in DeviceBinding.objects.filter(payment=pay, status="pending").select_related("location__router", "product"):
        start_binding(b)
    ShopSale.objects.filter(payment=pay, status="waiting").update(status="paid", mobile_reference=pay.mpesa_receipt or "")
    if pay.purpose == "hotspot" and pay.hotspot_purchase_id:
        add_loyalty(pay.hotspot_purchase.phone, pay.amount, pay.hotspot_purchase.location)


# ------------------------------------------------------------------------------------------------ loyalty
def loyalty_settings():
    from apps.core.models import SystemSetting

    s = SystemSetting.get("ops.loyalty", {}) or {}
    return {"enabled": bool(s.get("enabled")), "points_per_100": int(s.get("points_per_100", 10) or 10),
            "threshold": int(s.get("threshold", 500) or 500), "reward_product": s.get("reward_product")}


def add_loyalty(phone, amount, location=None):
    cfg = loyalty_settings()
    phone = _norm_phone(phone)
    if not cfg["enabled"] or not phone or not cfg["reward_product"]:
        return None
    pts = int(Decimal(amount) / 100 * cfg["points_per_100"])
    with transaction.atomic():
        acct, _ = LoyaltyAccount.objects.select_for_update().get_or_create(phone=phone)
        acct.points += pts
        acct.lifetime_points += pts
        reward = None
        if acct.points >= cfg["threshold"]:
            from apps.catalog.models import Product
            from apps.hotspot.models import Voucher

            product = Product.objects.filter(pk=cfg["reward_product"], category="hotspot").first()
            if product:
                acct.points -= cfg["threshold"]
                acct.rewards_issued += 1
                acct.last_reward_at = timezone.now()
                reward = Voucher.objects.create(code=Voucher.new_code(), password=Voucher.new_code()[:6], product=product,
                                                location=location, status="sold", phone=phone,
                                                valid_until=timezone.now() + timedelta(days=30))
                audit("ops.loyalty_reward", category="payment", target=reward, metadata={"phone": phone, "points": cfg["threshold"]})
        acct.save()
    from apps.ops.extras import notify_settings

    if reward and notify_settings()["hotspot"]:  # SMS costs money: only when "Messages for Hotspot buyers" is on
        from apps.notifications.providers import send_sms

        try:
            send_sms(phone, f"Thank you for buying NetPilot Wi-Fi! Your loyalty reward: free code {reward.code} "
                            f"({reward.product.name}), valid 30 days.")
        except Exception:  # noqa: BLE001
            pass
    return reward


# ------------------------------------------------------------------------------------------------ compensation
def _offline_routers(run):
    """Routers not seen for run.skip_offline_days days (or never): their customers had no service to lose."""
    from apps.network.models import Router

    if not run.skip_offline_days:
        return {}
    cutoff = timezone.now() - timedelta(days=run.skip_offline_days)
    from django.db.models import Q

    return {r.id: r.name for r in Router.objects.filter(Q(last_seen_at__lt=cutoff) | Q(last_seen_at=None))}


def _comp_targets(run):
    from apps.hotspot.models import Voucher
    from apps.subscriptions.models import Subscription

    skip = _offline_routers(run)
    rows = []
    if run.service_type in ("all", "pppoe", "static"):
        qs = (Subscription.objects.filter(status__in=("active", "grace"), expires_at__gt=run.outage_start,
                                          package__category="internet").select_related("customer", "package", "pppoe__router"))
        if run.service_type != "all":
            qs = qs.filter(package__internet__service_type=run.service_type)
        if run.router_id:
            qs = qs.filter(pppoe__router=run.router_id)
        if run.product_id:
            qs = qs.filter(package=run.product_id)
        if skip:
            qs = qs.exclude(pppoe__router__in=list(skip))
        for s in qs[:5000]:
            rows.append({"type": "plan", "id": s.pk, "who": str(s.customer), "plan": s.package.name,
                         "router": str(getattr(getattr(s, "pppoe", None), "router", "") or ""), "expires_at": s.expires_at.isoformat()})
    if run.service_type in ("all", "hotspot"):
        qs = (Voucher.objects.filter(status="active", first_used_at__lte=run.outage_end, expires_at__gt=timezone.now())
              .select_related("product", "location__router"))
        if run.router_id:
            qs = qs.filter(location__router=run.router_id)
        if run.product_id:
            qs = qs.filter(product=run.product_id)
        if skip:
            qs = qs.exclude(location__router__in=list(skip))
        for v in qs[:5000]:
            rows.append({"type": "code", "id": v.pk, "who": v.phone or v.code, "plan": v.product.name,
                         "router": str(getattr(v.location, "router", "") or "") or (v.location.name if v.location else "Any hotspot"),
                         "expires_at": v.expires_at.isoformat()})
    return rows


def preview_compensation(run):
    if run.outage_end <= run.outage_start:
        raise ValidationError("The outage must end after it starts.")
    run.affected = _comp_targets(run)
    run.skipped = sorted(_offline_routers(run).values())
    run.save(update_fields=["affected", "skipped", "updated_at"])
    return run


def outage_already_paid(start, end, router_ids=None, skip_run=None, skip_incident=None):
    """Has time already been given back for an outage overlapping start..end on these routers — by a compensation run,
    the automatic outage credit, or make-good days? Returns a short description, or "". One outage is paid once."""
    from django.db.models import Q

    from apps.network.models import NetworkIncident

    from .models import BulkChange, CompensationRun

    end = end or timezone.now()
    ids = [int(i) for i in (router_ids or []) if i]
    runs = CompensationRun.objects.filter(status="applied", outage_start__lt=end, outage_end__gt=start)
    if skip_run:
        runs = runs.exclude(pk=skip_run)
    if ids:
        runs = runs.filter(Q(router__isnull=True) | Q(router_id__in=ids))
    run = runs.order_by("-applied_at").first()
    if run:
        return f"compensation “{run.reason}” (+{run.minutes} min)"
    incs = (NetworkIncident.objects.filter(started_at__lt=end, is_planned=False)
            .filter(Q(resolved_at__isnull=True) | Q(resolved_at__gt=start)))
    if skip_incident:
        incs = incs.exclude(pk=skip_incident)
    if ids:
        incs = incs.filter(affected_routers__in=ids).distinct()
    for inc in incs:
        if inc.service_credit_applied or BulkChange.objects.filter(kind="makegood", filters__incident=inc.pk, undone_at__isnull=True).exists():
            return f"time already given for outage {inc.reference} ({inc.title})"
    return ""


def already_compensated(run):
    """An applied compensation for the same time, the same routers and the same kind of customers (so nobody is paid twice
    for one outage, whether by hand or from a draft)."""
    from django.db.models import Q

    from .models import CompensationRun

    qs = CompensationRun.objects.filter(status="applied", outage_start__lt=run.outage_end, outage_end__gt=run.outage_start).exclude(pk=run.pk)
    if run.router_id:
        qs = qs.filter(Q(router__isnull=True) | Q(router_id=run.router_id))
    if run.service_type != "all":
        qs = qs.filter(service_type__in=("all", run.service_type))
    return qs.order_by("-applied_at").first()


def apply_compensation(run, by):
    """Adds the minutes to every plan/code affected. Recorded as an outage credit (an allowed, explained reason)."""
    from apps.hotspot.models import HotspotSession, Voucher
    from apps.hotspot.services import provision_voucher
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import log

    if run.status == "applied":
        raise ValidationError("Already applied.")
    if run.status == "dismissed":
        raise ValidationError("This compensation was dismissed. Make a new one if it's needed after all.")
    if not is_owner(by):  # added minutes are internet time nobody paid for: the owner decides
        raise PermissionDenied("Only the owner can add compensation time to customers' plans.")
    outage_minutes = int((run.outage_end - run.outage_start).total_seconds() // 60)
    if run.minutes <= 0 or run.minutes > max(60, outage_minutes + 60) or run.minutes > 4320:
        raise ValidationError(f"Compensation can't be more than the outage itself (+1 hour), and at most 3 days. "
                              f"This outage was {outage_minutes} minutes.")
    if len((run.reason or "").strip()) < 5:
        raise ValidationError("Say what the outage was (it's recorded).")
    dup = already_compensated(run)
    if dup:
        when = timezone.localtime(dup.applied_at or dup.created_at)
        raise ValidationError(f"These customers were already compensated for this time: \"{dup.reason}\" "
                              f"(+{dup.minutes} min, {when:%d %b %H:%M}). Nobody is paid twice for one outage.")
    paid = outage_already_paid(run.outage_start, run.outage_end, [run.router_id] if run.router_id else None, skip_run=run.pk)
    if paid:
        raise ValidationError(f"This outage was already paid back: {paid}. Nobody is paid twice for one outage.")
    rows = _comp_targets(run)
    add = timedelta(minutes=run.minutes)
    now = timezone.now()
    done = []
    for r in rows:
        if r["type"] == "plan":
            s = Subscription.objects.filter(pk=r["id"]).first()
            if not s:
                continue
            fields = {"expires_at": s.expires_at + add}
            if s.status == "grace" and s.expires_at + add > now:
                fields.update(status="active", grace_until=None)
            Subscription.objects.filter(pk=s.pk).update(**fields)
            log(s, "outage_credit", compensation=run.pk, minutes=run.minutes, reason=run.reason[:120])
            try:
                from apps.network.provisioning import refresh_paid_time

                s.refresh_from_db()
                refresh_paid_time(s)
            except Exception:  # noqa: BLE001 — the 2-minute network check catches up
                pass
        else:
            v = Voucher.objects.filter(pk=r["id"]).select_related("location__router", "product__internet").first()
            if not v or not v.expires_at:
                continue
            v.expires_at += add
            v.save(update_fields=["expires_at"])
            HotspotSession.objects.filter(voucher=v, status="active").update(expires_at=v.expires_at)
            if v.location and v.location.router:
                try:
                    provision_voucher(v, v.location, seconds=int((v.expires_at - now).total_seconds()))
                except Exception:  # noqa: BLE001
                    pass
        done.append(r)
    sms = 0
    if run.notify:
        from apps.notifications.providers import send_sms

        for r in done:
            try:
                if r["type"] == "plan":
                    s = Subscription.objects.select_related("customer__user").get(pk=r["id"])
                    phone, end = s.customer.user.phone, s.expires_at
                else:
                    v = Voucher.objects.get(pk=r["id"])
                    phone, end = v.phone, v.expires_at
                if phone and end:
                    send_sms(phone, f"Sorry for the internet outage. We added {run.minutes} minutes to your plan — "
                                    f"it now runs until {timezone.localtime(end):%d %b %H:%M}.")
                    sms += 1
            except Exception:  # noqa: BLE001 — one failed SMS doesn't stop the rest
                continue
    run.skipped = sorted(_offline_routers(run).values())
    run.affected, run.status, run.applied_by, run.applied_at = done, "applied", by, now
    run.save()
    audit("ops.compensation_applied", category="subscription", target=run, actor=by,
          metadata={"count": len(done), "minutes": run.minutes, "reason": run.reason, "sms": sms, "skipped_routers": run.skipped})
    return run


# ------------------------------------------------------------------------------------------------ bulk changes
def _bulk_subs(filters):
    from apps.subscriptions.models import Subscription

    qs = Subscription.objects.filter(status__in=("active", "grace", "suspended", "expired"), package__category="internet")
    if filters.get("service_type"):
        qs = qs.filter(package__internet__service_type=filters["service_type"])
    if filters.get("router"):
        from django.db.models import Q

        qs = qs.filter(Q(pppoe__router=filters["router"]) | Q(router=filters["router"])).distinct()
    if filters.get("plan"):
        qs = qs.filter(package=filters["plan"])
    if filters.get("status"):
        qs = qs.filter(status=filters["status"])
    if filters.get("area"):  # coverage area: the customer's, or their router's
        from django.db.models import Q

        a = filters["area"]
        qs = qs.filter(Q(customer__coverage_zone=a) | Q(router__node__coverage_zone=a) | Q(pppoe__router__node__coverage_zone=a)).distinct()
    if filters.get("accounts"):  # pasted account numbers -> those customers
        found, _missing = accounts_lookup(filters["accounts"])
        filters = {**filters, "customers": found or [0]}
    if filters.get("customers"):  # customers ticked in the customer list: their latest internet plan each
        ids = [int(i) for i in filters["customers"] if str(i).isdigit()]
        latest = {}
        for s in Subscription.objects.filter(customer_id__in=ids, package__category="internet",
                                             status__in=("active", "grace", "suspended", "expired")).order_by("customer_id", "-created_at"):
            latest.setdefault(s.customer_id, s.pk)
        qs = qs.filter(pk__in=list(latest.values()))
    return qs.select_related("customer", "package", "pppoe")


def accounts_lookup(text):
    """Pasted account numbers (one per line, or with commas/spaces) -> (customer ids, numbers not found)."""
    import re

    from apps.customers.models import Customer

    if isinstance(text, (list, tuple)):
        text = " ".join(str(x) for x in text)
    wanted = [w.strip().upper() for w in re.split(r"[\s,;]+", str(text or "")) if w.strip()][:2000]
    got = dict(Customer.objects.filter(account_number__in=wanted).values_list("account_number", "id"))
    got_upper = {k.upper(): v for k, v in got.items()}
    return [got_upper[w] for w in wanted if w in got_upper], [w for w in dict.fromkeys(wanted) if w not in got_upper]


def snap(s):
    """What Undo needs to put a plan back as it was."""
    acct = getattr(s, "pppoe", None)
    return {"package": s.package_id, "router": s.router_id, "pppoe_router": acct.router_id if acct else None,
            "expires_at": s.expires_at.isoformat() if s.expires_at else None}


def record_changes(ids, before):
    from apps.subscriptions.models import Subscription

    after = {s.pk: snap(s) for s in Subscription.objects.filter(pk__in=ids).select_related("pppoe")}
    return {str(i): {"before": before[i], "after": after[i]} for i in ids if i in before and i in after}


BULK_MESSAGE = {"plan": "bulk_plan_changed", "router": "bulk_router_moved", "expiry": "bulk_expiry_changed", "makegood": "makegood_days",
                "transfer": "bulk_router_moved"}


def tell_customers(kind, sub_ids, extra=None):
    """WhatsApp (and the app) to the customers of a bulk change — only when the person asked for it. Never SMS."""
    from apps.notifications.services import notify
    from apps.subscriptions.models import Subscription

    code, n = BULK_MESSAGE.get(kind), 0
    if not code:
        return 0
    for s in Subscription.objects.filter(pk__in=sub_ids).select_related("customer__user", "package"):
        u = getattr(s.customer, "user", None)
        if not u:
            continue
        ctx = {"name": u.first_name or str(s.customer), "package": s.package.name, "price": f"{s.package.price:,.0f}",
               "expires": timezone.localtime(s.expires_at).strftime("%d %b %Y %H:%M") if s.expires_at else "", **(extra or {})}
        try:
            notify(u, code, ctx, channels=["whatsapp", "in_app"])
            n += 1
        except Exception:  # noqa: BLE001 — one message failing doesn't stop the rest
            logger.exception("bulk message to %s failed", u.pk)
    return n


def _sub_router(s):
    acct = getattr(s, "pppoe", None)
    return acct.router if acct and acct.router_id else s.router


def _bulk_check(kind, s, params, ctx):
    """What will happen to one plan in a bulk change: (change text, skip reason or ""). ``ctx`` holds the looked-up target."""
    from django.utils.dateformat import format as dformat

    if kind == "plan":
        new = ctx.get("plan")
        if not new:
            return "", ""
        if s.package_id == new.pk:
            return "", "already on this plan"
        cur_type = getattr(getattr(s.package, "internet", None), "service_type", "")
        new_type = getattr(getattr(new, "internet", None), "service_type", "")
        if cur_type and new_type and cur_type != new_type:
            return "", f"{cur_type.upper()} customer can't move to a {new_type.upper()} plan"
        plan_router = getattr(getattr(new, "internet", None), "router", None)
        r = _sub_router(s)
        if plan_router and r and plan_router.pk != r.pk:
            return "", f"{new.name} only works on {plan_router.name}"
        return f"{s.package.name} → {new.name}", ""
    if kind == "router":
        new = ctx.get("router")
        if not new:
            return "", ""
        r = _sub_router(s)
        if r and r.pk == new.pk:
            return "", "already on this router"
        plan_router = getattr(getattr(s.package, "internet", None), "router", None)
        note = f" (plan {s.package.name} is set for {plan_router.name} — check it works on {new.name})" if plan_router and plan_router.pk != new.pk else ""
        return f"{r.name if r else '—'} → {new.name}{note}", ""
    if kind == "expiry":
        new = ctx.get("expires_at")
        if not new:
            return "", ""
        if s.expires_at:
            days = (new - s.expires_at).total_seconds() / 86400
            delta = f"+{days:.1f} days" if days >= 0 else f"{days:.1f} days (shorter)"
        else:
            delta = "new end date"
        return f"{dformat(timezone.localtime(new), 'j M Y H:i')} ({delta})", ""
    return "", ""


def _bulk_ctx(kind, params, strict=False):
    from apps.catalog.models import Product
    from apps.network.models import Router

    params = params or {}
    if kind == "plan":
        p = Product.objects.filter(pk=params.get("plan") or None, category="internet").select_related("internet__router").first() if str(params.get("plan") or "").isdigit() else None
        if strict and not p:
            raise ValidationError({"plan": "Choose the new plan."})
        return {"plan": p}
    if kind == "router":
        r = Router.objects.filter(pk=params.get("router")).first() if str(params.get("router") or "").isdigit() else None
        if strict and not r:
            raise ValidationError({"router": "Choose the new router."})
        return {"router": r}
    if kind == "expiry":
        new = None
        try:
            if params.get("expires_at"):
                new = datetime.fromisoformat(str(params.get("expires_at")))
                new = timezone.make_aware(new) if timezone.is_naive(new) else new
        except (TypeError, ValueError):
            new = None
        if strict:
            if not new:
                raise ValidationError({"expires_at": "Pick the new expiry date and time."})
            if new < timezone.now() + timedelta(minutes=5):
                raise ValidationError({"expires_at": "Pick a time in the future — a past date would cut everyone off at once."})
            if new > timezone.now() + timedelta(days=366):
                raise ValidationError({"expires_at": "At most a year ahead."})
        return {"expires_at": new}
    raise ValidationError("Unknown change.")


def _bulk_scope(kind, filters):
    qs = _bulk_subs(filters)
    if kind == "expiry":
        qs = qs.filter(status__in=("active", "grace"))
    if kind == "router" and not filters.get("router") and not filters.get("customers") and not filters.get("accounts"):
        raise ValidationError({"router": "Choose the router to move customers FROM (moving every router's customers at once is almost always a mistake)."})
    return qs.select_related("package__internet__router", "router", "pppoe__router")


def bulk_preview(kind, filters, params=None):
    qs = _bulk_scope(kind, filters)
    ctx = _bulk_ctx(kind, params)
    rows = []
    for s in qs[:2000]:
        change, skip = _bulk_check(kind, s, params, ctx)
        rows.append({"id": s.pk, "who": str(s.customer), "plan": s.package.name, "status": s.status,
                     "expires_at": s.expires_at, "change": change, "skip": skip})
    return rows


def bulk_apply(kind, filters, params, reason, by):
    from apps.network import provisioning
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import _network, log

    if len((reason or "").strip()) < 5:
        raise ValidationError("Say why (it's recorded).")
    if kind == "expiry" and not is_owner(by):  # a later end date is internet time without payment
        raise PermissionDenied("Only the owner can change expiry dates in bulk.")
    if kind == "plan" and not is_owner(by):  # a faster plan is extra speed nobody paid for yet: the owner decides
        raise PermissionDenied("Only the owner can move customers to another plan in bulk.")
    if kind == "router" and not by.has_code("network.manage"):
        raise PermissionDenied()
    ctx = _bulk_ctx(kind, params, strict=True)
    found = _bulk_scope(kind, filters)
    if not found.exists():
        raise ValidationError("No customers with a plan match the selected criteria.")
    todo = [s for s in found[:2000] if not _bulk_check(kind, s, params, ctx)[1]]
    skipped = min(found.count(), 2000) - len(todo)
    if not todo:
        raise ValidationError("Nothing to change — every matching customer is skipped (see the reasons in the list).")
    before = {s.pk: snap(s) for s in todo}
    details = []
    if kind == "expiry":
        new = ctx["expires_at"]
        for s in todo:
            Subscription.objects.filter(pk=s.pk).update(expires_at=new)
            log(s, "extended", actor=by, reason=f"Bulk change: {reason}"[:200], expires_at=new.isoformat())
            try:
                s.refresh_from_db()
                provisioning.refresh_paid_time(s)
            except Exception:  # noqa: BLE001
                pass
            details.append(s.pk)
    elif kind == "plan":
        new = ctx["plan"]
        for s in todo:
            Subscription.objects.filter(pk=s.pk).update(package=new)
            log(s, "plan_changed", actor=by, reason=f"Bulk change: {reason}"[:200], to=new.name)
            s.refresh_from_db()
            if s.status in ("active", "grace"):
                _network(s, "change_profile")
            details.append(s.pk)
    elif kind == "router":
        router = ctx["router"]
        for s in todo:
            acct = getattr(s, "pppoe", None)
            if s.router_id != router.pk:
                Subscription.objects.filter(pk=s.pk).update(router=router)
                s.router = router  # provisioning below reads the router from this object
            if acct is None:  # hotspot / static plans: the plan's router is all there is to change
                log(s, "router_moved", actor=by, reason=f"Bulk change: {reason}"[:200], to=router.name)
                details.append(s.pk)
                continue
            old = acct.router
            acct.router = router
            acct.save(update_fields=["router"])
            log(s, "router_moved", actor=by, reason=f"Bulk change: {reason}"[:200], to=router.name)
            if s.status in ("active", "grace"):
                _network(s, "provision")
            if old and old != router:
                try:
                    from apps.network import mikrotik

                    mikrotik.call(old, "remove_ppp_secret", acct.username)
                except Exception:  # noqa: BLE001
                    pass
            details.append(s.pk)
    else:
        raise ValidationError("Unknown change.")
    bc = BulkChange.objects.create(kind=kind, filters=filters, params={k: str(v) for k, v in params.items()},
                                   reason=reason[:255], affected=len(details), details=details, by=by,
                                   changes=record_changes(details, before))
    if str(params.get("notify", "")).lower() in ("1", "true", "yes"):
        bc.notified = tell_customers(kind, details)
        bc.save(update_fields=["notified"])
    audit(f"ops.bulk_{kind}", category="subscription", target=bc, actor=by, metadata={"count": len(details), "skipped": skipped, "reason": reason})
    bc.skipped = skipped
    return bc


# ------------------------------------------------------------------------------------------------ messaging
def job_recipients(job):
    from apps.customers.models import Customer
    from apps.hotspot.models import HotspotPurchase

    phones = []
    if job.target == "phones":
        phones = [_norm_phone(p.strip()) for p in (job.phones or "").replace(",", "\n").splitlines() if p.strip()]
    elif job.target == "group" and job.group_id:
        phones = job.group.phone_list()
    elif job.target == "hotspot":
        phones = list(HotspotPurchase.objects.filter(status="paid", created_at__gte=timezone.now() - timedelta(days=30))
                      .values_list("phone", flat=True))
    else:
        qs = Customer.objects.filter(user__is_active=True).exclude(user__phone="")
        if job.target == "active":
            qs = qs.filter(subscriptions__status__in=("active", "grace"))
        elif job.target == "expired":
            qs = qs.filter(subscriptions__status__in=("expired", "suspended")).exclude(subscriptions__status__in=("active", "grace"))
        elif job.target == "package" and job.product_id:
            qs = qs.filter(subscriptions__package=job.product_id, subscriptions__status__in=("active", "grace", "expired"))
        elif job.target == "router" and job.router_id:
            qs = qs.filter(subscriptions__pppoe__router=job.router_id)
        phones = list(qs.values_list("user__phone", flat=True).distinct())
    return [p for p in dict.fromkeys(phones) if p]


def send_job(job):
    from apps.notifications import providers

    if job.status not in ("scheduled", "failed"):
        return job
    job.status = "sending"
    job.save(update_fields=["status", "updated_at"])
    phones = job_recipients(job)
    job.recipients = len(phones)
    sent = failed = 0
    for p in phones[:20000]:
        try:
            if job.channel == "whatsapp":
                providers.send_whatsapp(p, job.body, "")
            else:
                providers.send_sms(p, job.body)
            sent += 1
        except Exception:  # noqa: BLE001
            failed += 1
    job.sent_count, job.failed_count = sent, failed
    job.status = "sent" if sent or not phones else "failed"
    job.save()
    audit("ops.message_sent", category="notifications", target=job, metadata={"sent": sent, "failed": failed})
    return job


def send_due_messages():
    n = 0
    for job in MessageJob.objects.filter(status="scheduled", send_at__lte=timezone.now())[:20]:
        send_job(job)
        n += 1
    return n


def sms_balance():
    from apps.core.integrations import integration_mode

    mode = integration_mode("sms")
    if mode == "demo":
        return {"mode": "demo", "balance": None, "text": "Demo mode — no SMS is sent"}
    try:
        from django.conf import settings

        import requests

        user, key = settings.SMS.get("USERNAME"), settings.SMS.get("API_KEY")
        r = requests.get("https://api.africastalking.com/version1/user", params={"username": user},
                         headers={"apiKey": key, "Accept": "application/json"}, timeout=8)
        bal = r.json().get("UserData", {}).get("balance")
        return {"mode": mode, "balance": bal, "text": bal or "Unknown"}
    except Exception as exc:  # noqa: BLE001
        return {"mode": mode, "balance": None, "text": f"Couldn't read the SMS balance ({str(exc)[:60]})"}


# ------------------------------------------------------------------------------------------------ routers
BACKUP_SECTIONS = ("ppp/secret", "ppp/profile", "ip/hotspot", "ip/hotspot/user", "ip/hotspot/ip-binding", "ip/pool",
                   "ip/address", "queue/simple", "ip/firewall/nat", "interface/bridge/port", "radius", "ip/dns")


AGENT_PENDING = "Asked the site agent"


def backup_router(router, store_pending=True):
    """Save the router's settings. Routers behind Starlink are read through their site agent: the first call only asks
    the agent, and the answer is picked up by the next call a few minutes later. ``store_pending=False`` saves nothing
    while that answer is still on its way (returns None)."""
    from apps.network import mikrotik

    data, errors = {}, []
    for sec in BACKUP_SECTIONS:
        try:
            data[sec] = mikrotik.call(router, "read_path", sec)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{sec}: {str(exc)[:60]}")
    if not data and not store_pending and errors and all(AGENT_PENDING in e for e in errors):
        return None
    pending_only = not data and errors and all(AGENT_PENDING in e for e in errors)
    b = RouterConfigBackup.objects.create(
        router=router, ok=bool(data), sections=len(data), data=data,
        error=("The site agent hasn't answered — check it is running (Devices → Performance)." if pending_only else "; ".join(errors))[:255])
    # Keep the latest 7 GOOD backups. Failed attempts never push a good backup out: only the newest failure is kept.
    for old in RouterConfigBackup.objects.filter(router=router, ok=True).order_by("-created_at")[7:]:
        old.delete()
    for old in RouterConfigBackup.objects.filter(router=router, ok=False).order_by("-created_at")[1:]:
        old.delete()
    return b


def backup_all():
    """Every 5 minutes: each managed router gets one good backup a day. A failed or not-yet-answered try is repeated
    (agent routers: the answer is collected on the next round), and a failure is written down at most every 6 hours."""
    from apps.network.models import Router, RouterCommand

    now, out = timezone.now(), 0
    for r in Router.objects.filter(is_managed=True):
        if RouterConfigBackup.objects.filter(router=r, ok=True, created_at__gte=now - timedelta(hours=20)).exists():
            continue
        last_fail = RouterConfigBackup.objects.filter(router=r, ok=False).order_by("-created_at").first()
        if r.management != "agent" and last_fail and last_fail.created_at > now - timedelta(hours=1):
            continue  # a direct router that just failed: try again in an hour, not every 5 minutes
        if r.management == "agent" and (not r.agent_reported_at or r.agent_reported_at < now - timedelta(minutes=10)):
            # Its site agent isn't running: asking would only pile up requests. Say so (at most every 6 hours).
            if not (last_fail and last_fail.created_at > now - timedelta(hours=6)):
                new = RouterConfigBackup.objects.create(
                    router=r, ok=False, sections=0, data={},
                    error="The site agent isn't reporting, so this router can't be backed up. Start the agent (Devices → Install guides → Site agent).")
                RouterConfigBackup.objects.filter(router=r, ok=False).exclude(pk=new.pk).delete()
            continue
        # Agent routers: write "the agent isn't answering" only when a request has waited 15+ minutes (and at most
        # every 6 hours); a request that is simply on its way is collected next round.
        waiting_long = r.management == "agent" and RouterCommand.objects.filter(
            router=r, action="read_path", status__in=("queued", "sent"), created_at__lt=now - timedelta(minutes=15)).exists()
        b = backup_router(r, store_pending=(r.management != "agent" or waiting_long)
                          and not (last_fail and last_fail.created_at > now - timedelta(hours=6)))
        out += b is not None and b.ok
    return out


def backup_status():
    """For each managed router: when it last got a good backup, and whether that is recent enough."""
    from apps.network.models import Router

    now, rows = timezone.now(), []
    for r in Router.objects.filter(is_managed=True).order_by("name"):
        good = RouterConfigBackup.objects.filter(router=r, ok=True).order_by("-created_at").first()
        fail = RouterConfigBackup.objects.filter(router=r, ok=False).order_by("-created_at").first()
        state = "never" if not good else "ok" if good.created_at > now - timedelta(hours=30) else "old"
        rows.append({"router_id": r.pk, "router": r.name, "last_good_at": good.created_at if good else None,
                     "last_failed_at": fail.created_at if fail and (not good or fail.created_at > good.created_at) else None,
                     "last_error": fail.error if fail and (not good or fail.created_at > good.created_at) else "", "state": state,
                     "sample": r.is_demo})
    return rows


def auto_reboots():
    """Routers set to restart daily: restart once a day within 10 minutes after their time."""
    from apps.network import mikrotik
    from apps.network.models import Router

    now = timezone.localtime()
    n = 0
    for r in Router.objects.filter(auto_reboot_at__isnull=False, is_managed=True):
        due = now.replace(hour=r.auto_reboot_at.hour, minute=r.auto_reboot_at.minute, second=0, microsecond=0)
        if due <= now < due + timedelta(minutes=10) and r.last_auto_reboot_on != now.date():
            try:
                mikrotik.call(r, "reboot")
                audit("network.router_auto_reboot", category="network", target=r)
                n += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("auto reboot %s failed: %s", r, exc)
            Router.objects.filter(pk=r.pk).update(last_auto_reboot_on=now.date())
    return n


def discovery(router):
    """Every device the router can see, matched to who it belongs to."""
    from apps.hotspot.models import HotspotSession
    from apps.network import mikrotik

    leases = mikrotik.call(router, "dhcp_leases") or []
    try:
        arp = mikrotik.call(router, "read_path", "ip/arp") or []
    except Exception:  # noqa: BLE001
        arp = []
    seen = {}
    for l in leases:
        m = str(l.get("mac") or l.get("mac-address") or "").upper()
        seen[m or l.get("address")] = {"ip": l.get("address"), "mac": m, "hostname": l.get("host") or l.get("host-name") or "",
                                        "source": "DHCP", "status": l.get("status", "")}
    for a in arp:
        m = str(a.get("mac-address") or "").upper()
        if m and m not in seen:
            seen[m] = {"ip": a.get("address"), "mac": m, "hostname": "", "source": "ARP", "status": a.get("interface", "")}
    macs = [k for k in seen if k and ":" in k]
    who = {s.mac_address.upper(): (s.phone or (s.voucher.code if s.voucher else "")) for s in
           HotspotSession.objects.filter(status="active", mac_address__in=macs).select_related("voucher")}
    binds = {b.mac_address: f"Device pass: {b.name}" for b in DeviceBinding.objects.filter(mac_address__in=macs, status="active")}
    for k, row in seen.items():
        row["user"] = who.get(k) or binds.get(k) or ""
    return list(seen.values())


def diagnostics(router):
    """Quick checks of the things that most often break a hotspot or PPPoE site, each with what to do."""
    from apps.network import mikrotik

    checks = []

    def add(name, ok, detail, fix=""):
        checks.append({"check": name, "ok": ok, "detail": detail, "fix": "" if ok else fix})

    try:
        res = mikrotik.call(router, "resources") or {}
        add("Router answers NetPilot", True, f"RouterOS {res.get('version', '?')}, CPU {res.get('cpu_load', '?')}%")
        cpu = float(res.get("cpu_load") or 0)
        add("Router isn't overloaded", cpu < 85, f"CPU {cpu:.0f}%", "Too many users or a loop: check Queues and Traffic, or "
            "upgrade the router.")
    except Exception as exc:  # noqa: BLE001
        add("Router answers NetPilot", False, str(exc)[:120], "Check power and internet at the site, the VPN/agent, and the "
            "API user's password.")
        return checks
    try:
        hs = mikrotik.call(router, "read_path", "ip/hotspot") or []
        on = [h for h in hs if str(h.get("disabled")).lower() not in ("true", "yes")]
        add("Hotspot is switched on", bool(on) or not hs, f"{len(on)} of {len(hs)} hotspot server(s) on",
            "IP → Hotspot: enable the server, or use NetPilot → Router tools → Hotspot on.")
    except Exception:  # noqa: BLE001
        pass
    try:
        pools = mikrotik.call(router, "read_path", "ip/pool") or []
        leases = mikrotik.call(router, "dhcp_leases") or []
        size = 0
        for p in pools:
            for rng in str(p.get("ranges", "")).split(","):
                if "-" in rng:
                    a, b = rng.split("-")
                    size += max(0, int(b.split(".")[-1]) - int(a.split(".")[-1]) + 1)
        used = len(leases)
        add("Address pool has room", not size or used < size * 0.9, f"{used} addresses in use of about {size}",
            "The pool is nearly full: shorten DHCP lease time to 30m or make the pool bigger.")
    except Exception:  # noqa: BLE001
        pass
    try:
        rad = mikrotik.call(router, "read_path", "radius") or []
        add("RADIUS is set up", bool(rad) or router.provisioning_method != "radius",
            f"{len(rad)} RADIUS server(s)", "Run the router setup script from NetPilot (RADIUS section).")
    except Exception:  # noqa: BLE001
        pass
    try:
        dns = (mikrotik.call(router, "read_path", "ip/dns") or [{}])[0]
        servers = ", ".join(x for x in (dns.get("servers"), dns.get("dynamic-servers")) if x)
        remote = str(dns.get("allow-remote-requests", "")).lower() in ("true", "yes")
        add("Router answers name lookups", remote and bool(servers),
            f"servers: {servers}" if servers else "no name servers set",
            "IP → DNS: tick Allow Remote Requests and set servers 1.1.1.1,8.8.8.8." if not remote or not servers else "")
    except Exception:  # noqa: BLE001
        pass
    ping = mikrotik.call(router, "ping", "1.1.1.1", 3) or {}
    loss = float(ping.get("loss_percent") or 0)
    add("Internet reaches the router", loss < 50, f"{loss:.0f}% lost, {ping.get('avg_ms', '?')} ms",
        "Starlink/WAN problem: check the dish, the cable and ether1.")
    return checks


def load_balance_script(router, wan1="ether1", wan2="ether2", gw1="", gw2="", mode="failover"):
    gw1, gw2 = gw1 or "<WAN1-GATEWAY>", gw2 or "<WAN2-GATEWAY>"
    lines = [f"# NetPilot two-internet setup for {router.name} — {'share the load' if mode == 'pcc' else 'backup only'}",
             f"# {wan1} = main (e.g. Starlink), {wan2} = second line (fibre / 4G / second dish)",
             f"/ip firewall nat add chain=srcnat out-interface={wan2} action=masquerade comment=\"NetPilot: second internet\""]
    if mode == "pcc":
        lines += [
            "/ip firewall mangle add chain=prerouting in-interface=" + wan1 + " connection-mark=no-mark action=mark-connection new-connection-mark=wan1",
            "/ip firewall mangle add chain=prerouting in-interface=" + wan2 + " connection-mark=no-mark action=mark-connection new-connection-mark=wan2",
            "/ip firewall mangle add chain=prerouting dst-address-type=!local connection-mark=no-mark per-connection-classifier=both-addresses:2/0 action=mark-connection new-connection-mark=wan1",
            "/ip firewall mangle add chain=prerouting dst-address-type=!local connection-mark=no-mark per-connection-classifier=both-addresses:2/1 action=mark-connection new-connection-mark=wan2",
            "/ip firewall mangle add chain=prerouting connection-mark=wan1 action=mark-routing new-routing-mark=to-wan1",
            "/ip firewall mangle add chain=prerouting connection-mark=wan2 action=mark-routing new-routing-mark=to-wan2",
            ":do { /routing table add name=to-wan1 fib } on-error={}", ":do { /routing table add name=to-wan2 fib } on-error={}",
            f"/ip route add dst-address=0.0.0.0/0 gateway={gw1} routing-table=to-wan1 check-gateway=ping",
            f"/ip route add dst-address=0.0.0.0/0 gateway={gw2} routing-table=to-wan2 check-gateway=ping",
        ]
    lines += [
        f"/ip route add dst-address=0.0.0.0/0 gateway={gw1} distance=1 check-gateway=ping comment=\"NetPilot: main\"",
        f"/ip route add dst-address=0.0.0.0/0 gateway={gw2} distance=2 check-gateway=ping comment=\"NetPilot: backup\"",
        "# If the main line stops answering, traffic moves to the backup within ~10 seconds and back when it returns.",
    ]
    return "\n".join(lines) + "\n"


APP_DOMAINS = {
    "whatsapp": ["whatsapp.net", "whatsapp.com"], "facebook": ["facebook.com", "fbcdn.net", "messenger.com"],
    "instagram": ["instagram.com", "cdninstagram.com"], "tiktok": ["tiktok.com", "tiktokcdn.com", "tiktokv.com", "byteoversea.com"],
    "youtube": ["youtube.com", "googlevideo.com", "ytimg.com"], "x": ["x.com", "twitter.com", "twimg.com"],
    "telegram": ["telegram.org", "t.me"], "snapchat": ["snapchat.com", "sc-cdn.net"], "netflix": ["netflix.com", "nflxvideo.net"],
}


def app_bundle_script():
    """Router rules for app-only / social packages: users on such a package can only reach those apps."""
    from apps.catalog.models import InternetPackage

    lines = ["# NetPilot app-only & social bundles — paste on each venue router (Winbox → New Terminal)"]
    for pkg in InternetPackage.objects.exclude(allowed_apps=[]).select_related("product"):
        apps = [a for a in pkg.allowed_apps if a in APP_DOMAINS]
        if not apps:
            continue
        tag = f"np-app-{pkg.product.code}"[:40]
        lines.append(f"# {pkg.product.name}: {', '.join(apps)}")
        lines.append(f"/ip hotspot user profile set [find name=\"{pkg.profile_name}\"] address-list={tag}")
        for a in apps:
            for d in APP_DOMAINS[a]:
                lines.append(f"/ip firewall address-list add list={tag}-ok address={d} comment=NetPilot")
        lines += [f"/ip firewall filter add chain=forward src-address-list={tag} dst-address-list={tag}-ok action=accept comment=\"NetPilot: {pkg.product.name}\"",
                  f"/ip firewall filter add chain=forward src-address-list={tag} protocol=udp dst-port=53 action=accept",
                  f"/ip firewall filter add chain=forward src-address-list={tag} action=drop comment=\"NetPilot: other apps blocked on {pkg.product.name}\""]
    return "\n".join(lines) + "\n"


def _app_rules(tag, apps, label):
    plan = []
    for a in apps:
        for d in APP_DOMAINS.get(a, []):
            plan.append({"path": "ip/firewall/address-list", "data": {"list": f"{tag}-ok", "address": d, "comment": a}})
    plan += [{"path": "ip/firewall/filter", "top": True, "data": {"chain": "forward", "src-address-list": tag, "dst-address-list": f"{tag}-ok",
                                                               "action": "accept", "comment": f"{label}: allowed apps"}},
             {"path": "ip/firewall/filter", "top": True, "data": {"chain": "forward", "src-address-list": tag, "protocol": "udp",
                                                               "dst-port": "53", "action": "accept", "comment": "name lookups"}},
             {"path": "ip/firewall/filter", "top": True, "data": {"chain": "forward", "src-address-list": tag, "action": "drop",
                                                               "comment": f"{label}: everything else blocked"}}]
    return plan


def apply_app_rules(kind):
    """Save and Apply to Routers (app-only packages / social media bundles): put the rules and profiles on every
    hotspot venue router. Returns {routers_updated, routers_failed}."""
    from apps.catalog.models import InternetPackage
    from apps.hotspot.models import HotspotLocation
    from apps.network import mikrotik

    routers = {loc.router for loc in HotspotLocation.objects.select_related("router").filter(router__isnull=False)}
    done, failed = 0, []
    for r in routers:
        try:
            if kind == "apps":
                for pkg in InternetPackage.objects.exclude(allowed_apps=[]).select_related("product"):
                    tag = f"np-app-{pkg.product.code}"[:40]
                    mikrotik.call(r, "ensure_hotspot_profile", pkg.profile_name, pkg.rate_limit(), pkg.max_devices or 1, tag)
                    mikrotik.call(r, "apply_tagged", tag, _app_rules(tag, pkg.allowed_apps, f"NetPilot {pkg.product.name}"))
            else:
                pkgs = list(InternetPackage.objects.exclude(social_apps=[]).select_related("product"))
                apps = sorted({a for p in pkgs for a in p.social_apps})
                for p in pkgs:
                    mikrotik.call(r, "ensure_hotspot_profile", f"{p.profile_name}-social", p.rate_limit(), p.max_devices or 1, "np-social")
                mikrotik.call(r, "apply_tagged", "np-social", _app_rules("np-social", apps, "NetPilot social bundle") if apps else [])
            done += 1
        except Exception:  # noqa: BLE001 — offline router: reported; Save and Apply again later
            failed.append(r.name)
    return {"routers_updated": done, "routers_failed": sorted(failed)}


def social_script():
    """Router rules for social media bundles: once a bundle's data is used up the code moves to its "-social"
    profile, whose address list may only reach the chosen apps until the package time ends."""
    from apps.catalog.models import InternetPackage

    lines = ["# NetPilot social media bundles — paste on each venue router (Winbox → New Terminal)"]
    pkgs = list(InternetPackage.objects.exclude(social_apps=[]).select_related("product"))
    apps = sorted({a for p in pkgs for a in p.social_apps if a in APP_DOMAINS})
    if not pkgs or not apps:
        return lines[0] + "\n# No package is a social media bundle yet.\n"
    for a in apps:
        for d in APP_DOMAINS[a]:
            lines.append(f":do {{ /ip firewall address-list add list=np-social-ok address={d} comment=NetPilot }} on-error={{}}")
    lines += ["/ip firewall filter add chain=forward src-address-list=np-social dst-address-list=np-social-ok action=accept comment=\"NetPilot: social bundle apps\"",
              "/ip firewall filter add chain=forward src-address-list=np-social protocol=udp dst-port=53 action=accept",
              "/ip firewall filter add chain=forward src-address-list=np-social action=drop comment=\"NetPilot: data used up, only social apps\""]
    for p in pkgs:
        lines.append(f"# {p.product.name}: after {p.data_cap_mb} MB only {', '.join(p.social_apps)} until the time ends")
        lines.append(f":do {{ /ip hotspot user profile add name=\"{p.profile_name}-social\" rate-limit=\"{p.rate_limit()}\" address-list=np-social shared-users={p.max_devices or 1} }} on-error={{}}")
    return "\n".join(lines) + "\n"


def qos_script(router):
    """Fair sharing: every user gets an equal slice when the line is busy (PCQ), voice/video calls first."""
    return "\n".join([
        f"# NetPilot fair sharing & priority for {router.name}",
        "/queue type add name=np-down kind=pcq pcq-classifier=dst-address pcq-rate=0",
        "/queue type add name=np-up kind=pcq pcq-classifier=src-address pcq-rate=0",
        "/ip firewall mangle add chain=forward protocol=udp dst-port=3478-3481,19302-19309 action=mark-packet new-packet-mark=np-calls passthrough=no comment=\"NetPilot: calls first\"",
        "/ip firewall mangle add chain=forward protocol=udp port=53 action=mark-packet new-packet-mark=np-calls passthrough=no",
        "/queue tree add name=np-total parent=global max-limit=<YOUR-LINE-SPEED>M",
        "/queue tree add name=np-calls parent=np-total packet-mark=np-calls priority=1",
        "/queue tree add name=np-rest-down parent=np-total packet-mark=no-mark queue=np-down priority=8",
        "# With this, one heavy downloader can't slow everyone else down.",
    ]) + "\n"


def roaming_users():
    """Home customers online through a different router than the one they belong to."""
    from apps.network import mikrotik
    from apps.network.models import PPPoEAccount, Router

    out = []
    for r in Router.objects.filter(is_managed=True):
        try:
            active = mikrotik.call(r, "active_ppp") or []
        except Exception:  # noqa: BLE001
            continue
        names = [a.get("name") for a in active if a.get("name")]
        for acct in PPPoEAccount.objects.filter(username__in=names).exclude(router=r).select_related("subscription__customer", "router"):
            sub = acct.subscription
            out.append({"id": sub.id, "customer_id": sub.customer_id, "username": acct.username, "customer": str(sub.customer),
                        "home_router": str(acct.router or "—"), "now_on": r.name, "now_on_id": r.id, "plan": sub.package.name,
                        "type": getattr(getattr(sub.package, "internet", None), "service_type", "pppoe"),
                        "created_at": sub.created_at, "expires_at": sub.expires_at, "status": sub.status, "online": True})
    return out


def online_logins():
    from apps.network import mikrotik
    from apps.network.models import Router

    names = {}
    for r in Router.objects.filter(is_managed=True):
        try:
            for a in mikrotik.call(r, "active_ppp") or []:
                if a.get("name"):
                    names[a["name"]] = {"router": r.name, "address": a.get("address"), "uptime": a.get("uptime"),
                                        "mac": a.get("caller-id") or a.get("caller_id") or a.get("mac")}
        except Exception:  # noqa: BLE001
            continue
    return names


# ------------------------------------------------------------------------------------------------ importing from a router
def import_scan(router):
    from apps.network import mikrotik
    from apps.network.models import PPPoEAccount

    rows = mikrotik.call(router, "read_path", "ppp/secret") or []
    known = set(PPPoEAccount.objects.filter(username__in=[r.get("name") for r in rows]).values_list("username", flat=True))
    return [{"username": r.get("name"), "profile": r.get("profile", ""), "disabled": r.get("disabled"),
             "known": r.get("name") in known} for r in rows if r.get("name")]


def import_logins(router, rows, package, by, default_password, active_until=None, reason=""):
    """Bring existing customers over from a router. They wait for payment unless the owner sets the date their
    current paid time ends (a migration: recorded with a reason)."""
    from apps.accounts.models import User
    from apps.customers.services import create_customer_for_user
    from apps.network.models import PPPoEAccount
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import log

    if active_until and not is_owner(by):
        raise PermissionDenied("Only the owner can bring customers over as already paid.")
    if active_until and len((reason or "").strip()) < 5:
        raise ValidationError("Say why these customers are already paid (e.g. paid on the old system).")
    if len(default_password or "") < 6:
        raise ValidationError("Choose a login password of at least 6 characters (router passwords can't be read).")
    created = 0
    for row in rows[:2000]:
        name = re.sub(r"[^A-Za-z0-9._@-]", "", str(row.get("username") or ""))[:60]
        if not name or PPPoEAccount.objects.filter(username=name).exists():
            continue
        with transaction.atomic():
            email = f"{name.lower()}@imported.netpilot.local"
            user = User.objects.filter(email=email).first() or User.objects.create_user(
                email=email, phone="", first_name=str(row.get("name") or name)[:30], last_name="", role="residential_customer")
            user.set_unusable_password()
            user.save()
            cust = getattr(user, "customer", None) or create_customer_for_user(user, "residential")
            sub = Subscription.objects.create(customer=cust, package=package, router=router,
                                              status="active" if active_until else "awaiting_payment",
                                              starts_at=timezone.now() if active_until else None,
                                              expires_at=active_until)
            acct = PPPoEAccount(subscription=sub, router=router, username=name, profile=package.internet.profile_name
                                if hasattr(package, "internet") else "default")
            acct.password = default_password
            acct.save()
            log(sub, "activated" if active_until else "imported", actor=by,
                reason=(f"Imported from {router.name}: {reason}" if active_until else f"Imported from {router.name}")[:200])
        created += 1
    audit("ops.pppoe_import", category="customer", target=router, actor=by,
          metadata={"created": created, "as_paid": bool(active_until), "reason": reason})
    return created


# ------------------------------------------------------------------------------------------------ stock & shop
@transaction.atomic
def move_stock(item, kind, quantity, by, reason="", to_location=""):
    from apps.coverage.models import InventoryItem

    item = InventoryItem.objects.select_for_update().get(pk=item.pk)
    q = int(quantity)
    if kind == "adjust":
        delta = q - item.quantity
    elif kind in ("in",):
        delta = abs(q)
    else:
        delta = -abs(q)
    if item.quantity + delta < 0:
        raise ValidationError(f"Only {item.quantity} of {item.name} in stock.")
    if kind != "transfer":
        item.quantity += delta
    if kind == "transfer" and to_location:
        item.location = to_location[:120]
        delta = 0
    item.save()
    m = StockMovement.objects.create(item=item, kind=kind, quantity=delta, balance_after=item.quantity, reason=reason[:255],
                                     to_location=to_location[:120], by=by)
    return m


def shop_sale(lines, method, by, cash=0, mobile=0, reference="", phone="", customer_name=""):
    from apps.coverage.models import InventoryItem

    if not lines:
        raise ValidationError("Add something to the sale.")
    total = Decimal(0)
    clean = []
    for ln in lines:
        item = InventoryItem.objects.filter(pk=ln.get("item")).first()
        qty = int(ln.get("quantity") or 1)
        price = Decimal(str(ln.get("price") if ln.get("price") not in (None, "") else (getattr(item, "unit_cost", 0) or 0)))
        if not item or qty <= 0 or price < 0:
            raise ValidationError("Check the items in the sale.")
        clean.append((item, qty, price))
        total += price * qty
    cash, mobile = Decimal(str(cash or 0)), Decimal(str(mobile or 0))
    if method == "cash":
        cash, mobile = total, Decimal(0)
    elif method == "mpesa":
        cash, mobile = Decimal(0), total
    elif cash + mobile != total:
        raise ValidationError(f"Cash + M-Pesa must add up to KES {total:,.2f}.")
    with transaction.atomic():
        for item, qty, _ in clean:
            move_stock(item, "sale", qty, by, reason="Shop sale")
        sale = ShopSale.objects.create(number=seq(ShopSale, "S"), customer_name=customer_name[:120], phone=_norm_phone(phone),
                                       lines=[{"item": i.pk, "name": i.name, "quantity": q, "price": str(p)} for i, q, p in clean],
                                       total=total, method=method, cash_amount=cash, mobile_amount=mobile,
                                       mobile_reference=reference[:40], cashier=by,
                                       status="paid" if (mobile == 0 or reference) else "waiting")
    if sale.status == "waiting":
        if not sale.phone:
            raise ValidationError("Enter the customer's phone for the M-Pesa prompt, or the M-Pesa code they paid with.")
        from apps.payments.services import initiate_payment

        pay = initiate_payment(purpose="other", amount=mobile, phone=sale.phone, description=f"NetPilot shop {sale.number}")
        sale.payment = pay
        sale.save(update_fields=["payment", "updated_at"])
    audit("ops.shop_sale", category="payment", target=sale, actor=by, metadata={"total": str(total), "method": method})
    return sale


def drawer_summary(day):
    from apps.payments.models import Expense

    sales = ShopSale.objects.filter(created_at__date=day).exclude(status="void")
    cash_in = sales.aggregate(s=Sum("cash_amount"))["s"] or Decimal(0)
    mobile = sales.filter(status="paid").aggregate(s=Sum("mobile_amount"))["s"] or Decimal(0)
    cash_out = Expense.objects.filter(expense_date=day, description__icontains="[cash]").aggregate(s=Sum("amount"))["s"] or Decimal(0)
    by_item = {}
    for s in sales:
        for ln in s.lines:
            r = by_item.setdefault(ln["name"], {"item": ln["name"], "quantity": 0, "revenue": Decimal(0)})
            r["quantity"] += int(ln["quantity"])
            r["revenue"] += Decimal(ln["price"]) * int(ln["quantity"])
    by_cashier = {}
    for s in sales:
        k = str(s.cashier or "—")
        r = by_cashier.setdefault(k, {"cashier": k, "sales": 0, "total": Decimal(0)})
        r["sales"] += 1
        r["total"] += s.total
    return {"day": day, "sales": sales.count(), "total": sum((s.total for s in sales), Decimal(0)), "cash_in": cash_in,
            "mobile": mobile, "cash_out": cash_out, "by_item": list(by_item.values()), "by_cashier": list(by_cashier.values())}


def receive_po(po, by):
    from apps.coverage.models import InventoryItem
    from apps.payments.models import Expense

    if po.status == "received":
        raise ValidationError("Already received.")
    total = Decimal(0)
    with transaction.atomic():
        for ln in po.lines:
            item = InventoryItem.objects.filter(pk=ln.get("item")).first()
            qty = int(ln.get("quantity") or 0)
            cost = Decimal(str(ln.get("unit_cost") or 0))
            if item and qty > 0:
                move_stock(item, "in", qty, by, reason=f"Purchase order {po.number}")
                if cost:
                    item.unit_cost = cost
                    item.save(update_fields=["unit_cost"])
            total += cost * qty
        po.status, po.received_at, po.total = "received", timezone.now(), total
        po.save()
        if total:
            Expense.objects.create(category="equipment", supplier=po.supplier, description=f"Purchase order {po.number}",
                                   amount=total, expense_date=timezone.localdate(), is_capital=True, recorded_by=by)
    audit("ops.po_received", category="payment", target=po, actor=by, metadata={"total": str(total)})
    return po


def process_recurring():
    from apps.payments.models import Expense

    from .models import RecurringExpense

    today = timezone.localdate()
    step = {"daily": 1, "weekly": 7, "monthly": 30, "quarterly": 91, "yearly": 365}
    n = 0
    for r in RecurringExpense.objects.filter(is_active=True, next_due__lte=today):
        while r.next_due <= today:
            Expense.objects.create(category=r.category if r.category in dict(Expense.CATEGORY_CHOICES) else "other",
                                   supplier=r.supplier, description=f"{r.title} (recurring)", amount=r.amount,
                                   expense_date=r.next_due)
            if r.period == "monthly":
                m = r.next_due.month % 12 + 1
                y = r.next_due.year + (1 if m == 1 else 0)
                r.next_due = r.next_due.replace(year=y, month=m, day=min(r.next_due.day, 28))
            else:
                r.next_due = r.next_due + timedelta(days=step.get(r.period, 30))
            n += 1
        r.save(update_fields=["next_due", "updated_at"])
    return n


def quote_total(lines):
    return sum((Decimal(str(l.get("unit_price") or 0)) * Decimal(str(l.get("quantity") or 1)) for l in lines or []), Decimal(0))


def quote_to_invoice(quote, by):
    from apps.payments.models import Invoice, InvoiceLine
    from apps.payments.services import next_invoice_number, recalc_invoice

    if not quote.customer_id:
        raise ValidationError("Link the quote to a customer first.")
    if quote.status == "accepted":
        raise ValidationError("This quote was already turned into an invoice.")
    inv = Invoice.objects.create(number=next_invoice_number(), customer=quote.customer, status="issued",
                                 issue_date=timezone.localdate(), due_date=timezone.localdate() + timedelta(days=14),
                                 notes=f"From quote {quote.number}")
    for l in quote.lines:
        InvoiceLine.objects.create(invoice=inv, description=str(l.get("description") or "Item")[:255],
                                   quantity=Decimal(str(l.get("quantity") or 1)), unit_price=Decimal(str(l.get("unit_price") or 0)),
                                   # The client is billed what they were quoted: tax only where the quote line had it.
                                   tax_rate=Decimal(str(l.get("tax_rate") or 0)))
    recalc_invoice(inv)
    quote.status = "accepted"
    quote.save(update_fields=["status", "updated_at"])
    audit("ops.quote_invoiced", category="payment", target=quote, actor=by, metadata={"invoice": inv.number})
    return inv


# ------------------------------------------------------------------------------------------------ payroll
def approve_salary(sp, by, how="mpesa", reference=""):
    """Sending money: the owner approves, never the person who asked, and never twice."""
    if sp.status != "requested":
        raise ValidationError("This payment isn't waiting for approval.")
    if not is_owner(by):
        raise PermissionDenied("Only the owner can approve and send pay.")
    if sp.requested_by_id == by.pk and not sp.requested_by.role in OWNER_ROLES:
        raise PermissionDenied("Someone else must approve pay you requested.")
    if how == "manual":
        if not str(reference).strip():
            raise ValidationError("Enter how it was paid (M-Pesa code, cheque or bank reference).")
        sp.status, sp.reference = "paid_manual", str(reference)[:60]
    else:
        from apps.core.integrations import integration_mode

        mode = integration_mode("mpesa")
        if mode == "demo":
            sp.status, sp.reference = "sent", f"DEMO{secrets.token_hex(4).upper()}"
            sp.note = (sp.note + " · demo mode: no money moved").strip(" ·")[:255]
        else:
            raise ValidationError("Sending pay by M-Pesa needs M-Pesa B2C (business-to-customer) keys from Safaricom. "
                                  "Until they're added, pay by other means and choose 'Paid another way'.")
    sp.approved_by, sp.sent_at = by, timezone.now()
    sp.save()
    # Pay that went out is a cost: record it under Expenses (Salaries) so net income is right. Demo sends move no
    # money, so they aren't recorded.
    if sp.status == "paid_manual" or not sp.reference.startswith("DEMO"):
        from apps.payments.models import Expense

        Expense.objects.create(category="salaries", amount=sp.amount, expense_date=timezone.localdate(), recorded_by=by,
                               description=f"Pay: {sp.profile.name}{f' — {sp.period}' if sp.period else ''} ({sp.reference})"[:255])
    audit("ops.salary_paid", category="payment", target=sp, actor=by,
          metadata={"amount": str(sp.amount), "to": sp.profile.name, "how": how, "reference": sp.reference})
    return sp


# ------------------------------------------------------------------------------------------------ M-Pesa backup phone
SMS_RE = re.compile(r"(?P<code>[A-Z0-9]{10})\s+Confirmed\.?\s*(?:You have received\s*)?Ksh\s?(?P<amount>[\d,]+(?:\.\d{1,2})?)\s+"
                    r"(?:received\s+)?from\s+(?P<name>.+?)\s+(?P<phone>(?:\+?254|0)\d{9})", re.I | re.S)


def forwarder_token():
    t = secrets.token_urlsafe(32)
    return t, hashlib.sha256(t.encode()).hexdigest()


def ingest_sms(token, text):
    from apps.payments.models import Payment
    from apps.payments.services import fulfil_payment

    fw = SmsForwarder.objects.filter(token_hash=hashlib.sha256(str(token or "").encode()).hexdigest(), is_active=True).first()
    if not fw:
        raise PermissionDenied("Unknown phone.")
    fw.last_seen_at = timezone.now()
    fw.save(update_fields=["last_seen_at"])
    m = SMS_RE.search(str(text or ""))
    if not m:
        return {"status": "ignored", "detail": "Not an M-Pesa payment message"}
    code = m.group("code").upper()
    amount = Decimal(m.group("amount").replace(",", ""))
    phone = _norm_phone(m.group("phone"))
    if ForwardedPayment.objects.filter(receipt=code).exists() or Payment.objects.filter(mpesa_receipt=code).exists():
        return {"status": "duplicate"}
    since = timezone.now() - timedelta(minutes=30)
    pay = (Payment.objects.filter(status__in=("pending", "processing", "failed", "timeout"), amount=amount,
                                  created_at__gte=since, mpesa_receipt__isnull=True, fulfilled_at__isnull=True)
           .filter(Q(phone=phone) | Q(payer_phone=phone)).order_by("-created_at").first())
    status = "unmatched"
    if pay:
        with transaction.atomic():
            pay.mpesa_receipt, pay.status, pay.environment = code, "completed", "live"
            pay.verified_at, pay.verification_method = timezone.now(), "sms_forwarder"
            pay.payer_name = m.group("name").strip()[:120]
            pay.save()
            transaction.on_commit(lambda: fulfil_payment(pay.pk))
        status = "matched"
    fp = ForwardedPayment.objects.create(forwarder=fw, receipt=code, amount=amount, phone=phone,
                                         payer_name=m.group("name").strip()[:120], raw=str(text)[:1000], status=status, payment=pay)
    audit("ops.sms_payment", category="payment", target=fp, metadata={"receipt": code, "amount": str(amount), "matched": bool(pay)})
    if status == "unmatched":
        from apps.core.operations import _alert

        _alert(f"money.sms_unmatched.{code}", "warning", "M-Pesa payment with no order",
               f"KES {amount} from {phone} ({code}) arrived on the backup phone but matches no waiting order. "
               "Find the customer and give service manually if they paid for something.")
    return {"status": status, "receipt": code}


# ------------------------------------------------------------------------------------------------ recycle bin
def restore_record(rec, by):
    from django.core import serializers

    if rec.restored_at:
        raise ValidationError("Already restored.")
    try:
        for obj in serializers.deserialize("json", rec.data):
            obj.save()
    except Exception as exc:  # noqa: BLE001
        raise ValidationError(f"It can't be put back automatically ({str(exc)[:120]}). Something it belonged to was deleted too.")
    rec.restored_at, rec.restored_by = timezone.now(), by
    rec.save(update_fields=["restored_at", "restored_by", "updated_at"])
    audit("ops.restored", category="general", target=rec, actor=by, metadata={"model": rec.model_label, "id": rec.object_id})
    return rec


# ------------------------------------------------------------------------------------------------ fibre & TR-069 devices
def sync_optical_units():
    """SmartOLT: refresh ONUs (demo mode makes realistic sample data)."""
    from apps.core.models import SystemSetting

    from .models import OpticalUnit

    cfg = SystemSetting.get("ops.smartolt", {}) or {}
    now = timezone.now()
    if not cfg.get("url"):
        if not OpticalUnit.objects.exists():
            for i, (st, rx) in enumerate([("online", -19.2), ("online", -22.8), ("los", None), ("waiting", None), ("offline", -27.5)]):
                OpticalUnit.objects.create(serial=f"HWTC{1000 + i:08d}", olt_name="Demo OLT", port=f"0/1/{i + 1}",
                                           model="HG8546M", status=st, rx_power=rx, tx_power=2.1 if rx else None,
                                           vlan=100 if st != "waiting" else None, last_seen_at=now if st == "online" else None,
                                           is_demo=True)
        return {"mode": "demo", "count": OpticalUnit.objects.count()}
    import requests

    from apps.core.crypto import decrypt_value

    r = requests.get(cfg["url"].rstrip("/") + "/api/onu/get_all_onus_details",
                     headers={"X-Token": decrypt_value(cfg.get("key", ""))}, timeout=15)
    r.raise_for_status()
    n = 0
    for o in r.json().get("onus", []):
        OpticalUnit.objects.update_or_create(serial=o.get("sn"), defaults={
            "olt_name": o.get("olt_name", ""), "port": f"{o.get('board')}/{o.get('port')}/{o.get('onu')}",
            "model": o.get("onu_type_name", ""), "status": {"Online": "online", "LOS": "los", "Offline": "offline"}.get(o.get("status"), "offline"),
            "rx_power": _f(o.get("signal_1310")), "vlan": o.get("vlan") or None, "last_seen_at": now})
        n += 1
    return {"mode": "live", "count": n}


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def sync_managed_devices():
    from apps.core.models import SystemSetting

    from .models import ManagedDevice

    cfg = SystemSetting.get("ops.genieacs", {}) or {}
    now = timezone.now()
    if cfg.get("url"):
        from .acs import sync

        return sync()
    if not cfg.get("url"):
        if not ManagedDevice.objects.exists():
            for i in range(4):
                ManagedDevice.objects.create(serial=f"ZTEG{2000 + i:08d}", model="F670L", manufacturer="ZTE",
                                             ssid=f"NetPilot-{i + 1}", ip_address=f"10.10.0.{20 + i}", rx_power=-20.5 - i,
                                             tx_power=2.3, firmware="V9.0.10", online=i != 3,
                                             last_inform_at=now - timedelta(minutes=2 if i != 3 else 300), is_demo=True)
        return {"mode": "demo", "count": ManagedDevice.objects.count()}


# ------------------------------------------------------------------------------------------------ hotspot portal helpers
def package_visible(product, when=None):
    """Night plans etc.: is this Wi-Fi package offered right now?"""
    if not (product.visible_from or product.visible_until or product.visible_days):
        return True
    now = timezone.localtime(when or timezone.now())
    if product.visible_days and str(now.weekday()) not in product.visible_days:
        return False
    t = now.time()
    a, b = product.visible_from, product.visible_until
    if a and b:
        return a <= t < b if a <= b else (t >= a or t < b)  # overnight windows (e.g. 22:00–06:00)
    if a:
        return t >= a
    if b:
        return t < b
    return True
