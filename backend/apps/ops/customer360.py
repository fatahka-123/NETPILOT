"""Customers, the way other ISP panels do it — plus NetPilot's safety rules.

* Add new user in one step: login details, service type, router, static IP from the free ones, SMS group, location,
  custom details (ID number, ONU serial…) and "activate now".
* One page per customer: details, order history, activation history, live traffic, data use, messages sent, fair
  usage (FUP), a health score, a timeline, and Recharge / Edit / Sync / Send message.

Nobody gets internet without paying. "Activate now" and "Recharge" only ever:
  - send an M-Pesa prompt to the customer's phone (service starts when Safaricom confirms),
  - use an M-Pesa payment that already arrived without a matching account (by its M-Pesa code),
  - record cash/bank money received (finance staff only, receipt number required, each receipt once),
  - use the customer's prepaid account balance, or
  - on installation day only: internet until midnight, once per customer, by staff allowed to manage subscriptions
    (recorded with their name)."""
import ipaddress
import re
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

from .services import is_owner

SERVICE_TYPES = ("hotspot", "pppoe", "static", "other")


def _need(user, *codes):
    if not (is_owner(user) or any(user.has_code(c) for c in codes)):
        raise PermissionDenied("This isn't part of your role.")


def _phone(p):
    from apps.accounts.validators import normalize_ke_phone

    p = (p or "").strip()
    if not p:
        return ""
    try:
        return normalize_ke_phone(p)
    except Exception:  # noqa: BLE001 — keep foreign numbers as typed (digits and +)
        return re.sub(r"[^\d+]", "", p)[:15]


def _split_name(full):
    parts = (full or "").strip().split()
    return (parts[0] if parts else "")[:80], " ".join(parts[1:])[:80]


def new_password(n=6):
    return "".join(secrets.choice("23456789") for _ in range(n))


def service_type_of(sub):
    if not sub:
        return "other"
    if sub.package.category == "hotspot":
        return "hotspot"
    return getattr(getattr(sub.package, "internet", None), "service_type", "other") or "other"


def current_sub(customer):
    from apps.subscriptions.services import home_subscription

    return home_subscription(customer)


# ------------------------------------------------------------------------------------------------ duplicates
def duplicates(phone="", email="", username="", name=""):
    """Existing customers with the same phone, email, login or full name — shown before a second account is made by
    mistake."""
    from apps.customers.models import Customer
    from apps.network.models import PPPoEAccount

    out = []
    phone = _phone(phone)
    if phone:
        for c in Customer.objects.filter(user__phone=phone).select_related("user")[:3]:
            out.append({"id": c.id, "name": c.display_name, "account": c.account_number, "matched": "phone"})
    if email:
        for c in Customer.objects.filter(user__email__iexact=email.strip()).select_related("user")[:3]:
            out.append({"id": c.id, "name": c.display_name, "account": c.account_number, "matched": "email"})
    words = [w for w in (name or "").split() if len(w) > 1]
    if len(words) >= 2:
        from django.db.models import Q

        for c in Customer.objects.filter(Q(user__first_name__iexact=words[0], user__last_name__iexact=" ".join(words[1:]))
                                         | Q(business_name__iexact=" ".join(words))).select_related("user")[:3]:
            out.append({"id": c.id, "name": c.display_name, "account": c.account_number, "matched": "name"})
    if username:
        a = PPPoEAccount.objects.filter(username__iexact=username.strip()).select_related("subscription__customer").first()
        if a:
            c = a.subscription.customer
            out.append({"id": c.id, "name": c.display_name, "account": c.account_number, "matched": "username"})
    seen, uniq = set(), []
    for d in out:
        if (d["id"], d["matched"]) not in seen:
            seen.add((d["id"], d["matched"]))
            uniq.append(d)
    return uniq


# ------------------------------------------------------------------------------------------------ static IPs
def free_ips(router, limit=60, pool=""):
    """Free addresses for static-IP customers on this router: from the static plan's pool (Packages/Plans → Static IP
    Plans → Pool) when given, else its customer subnets/pools, minus addresses already given out and the gateway."""
    from apps.network import mikrotik
    from apps.network.models import PPPoEAccount

    used = set(PPPoEAccount.objects.exclude(remote_address=None).values_list("remote_address", flat=True))
    ranges = []
    if pool:
        for s in router.subnets.filter(pool_name=pool):
            ranges.append(s.pool_range or s.cidr)
            if s.gateway:
                used.add(str(s.gateway))
        if not ranges:
            try:
                for p in mikrotik.call(router, "read_path", "ip/pool") or []:
                    if str(p.get("name", "")) == pool:
                        ranges.extend(str(p.get("ranges", "")).split(","))
            except Exception:  # noqa: BLE001
                pass
    for s in ([] if ranges else router.subnets.all()):
        if s.pool_range:
            ranges.append(s.pool_range)
        elif s.cidr:
            ranges.append(s.cidr)
        if s.gateway:
            used.add(str(s.gateway))
    if not ranges:
        try:
            for p in mikrotik.call(router, "read_path", "ip/pool") or []:
                if "static" in str(p.get("name", "")).lower() or "pppoe" in str(p.get("name", "")).lower():
                    ranges.extend(str(p.get("ranges", "")).split(","))
        except Exception:  # noqa: BLE001 — router not reachable: no suggestions, the address can still be typed
            pass
    out = []
    for r in ranges:
        r = r.strip()
        try:
            if "/" in r:
                hosts = ipaddress.ip_network(r, strict=False).hosts()
            elif "-" in r:
                a, b = [ipaddress.ip_address(x.strip()) for x in r.split("-", 1)]
                hosts = (ipaddress.ip_address(i) for i in range(int(a), int(b) + 1))
            else:
                continue
        except ValueError:
            continue
        for h in hosts:
            ip = str(h)
            if ip.endswith(".1") or ip in used:
                continue
            out.append(ip)
            if len(out) >= limit:
                return out
    return out


def _check_static_ip(ip, exclude_acct=None):
    from apps.network.models import PPPoEAccount

    try:
        ipaddress.ip_address(ip)
    except ValueError:
        raise ValidationError({"ip_address": "Enter a valid IP address, e.g. 10.20.0.15."})
    qs = PPPoEAccount.objects.filter(remote_address=ip)
    if exclude_acct:
        qs = qs.exclude(pk=exclude_acct.pk)
    if qs.exists():
        raise ValidationError({"ip_address": f"{ip} is already given to {qs.first().username}."})


# ------------------------------------------------------------------------------------------------ SMS groups
def _set_groups(phone, group_ids):
    from .models import SmsGroup

    if not phone:
        return
    want = {int(g) for g in (group_ids or []) if str(g).isdigit()}
    for g in SmsGroup.objects.all():
        phones = g.phone_list()
        if g.id in want and phone not in phones:
            g.phones = (g.phones.rstrip() + "\n" + phone).strip()
            g.save(update_fields=["phones", "updated_at"])
        elif g.id not in want and phone in phones:
            g.phones = "\n".join(p for p in phones if p != phone)
            g.save(update_fields=["phones", "updated_at"])


def groups_of(phone):
    from .models import SmsGroup

    return [g.id for g in SmsGroup.objects.all() if phone and phone in g.phone_list()]


# ------------------------------------------------------------------------------------------------ paying / activating
def _midnight():
    t = timezone.localtime(timezone.now())
    return (t + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def pay_for(customer, sub, method, by, *, phone="", reference="", amount=None, mpesa_code=""):
    """Start or record payment for a home plan. Service starts only from a real payment (or the one-off
    installation-day access). Returns a short result for the screen."""
    from apps.payments.models import Payment
    from apps.payments.services import fulfil_payment, initiate_payment, record_manual_payment
    from apps.subscriptions import services as subs

    price = Decimal(sub.package.price)
    if method == "mpesa":
        _need(by, "customers.create", "customers.manage")
        phone = _phone(phone or customer.user.phone)
        if not phone:
            raise ValidationError({"phone": "Enter the M-Pesa number to send the prompt to."})
        pay = initiate_payment(customer=customer, purpose="renewal", amount=price, subscription=sub, phone=phone,
                               initiated_by=by, description=f"{sub.package.name}")
        return {"method": "mpesa", "payment": pay.id, "status": pay.status,
                "message": f"M-Pesa prompt for KES {price:,.0f} sent to {phone}. Service starts when they enter their PIN."}
    if method in ("cash", "bank"):
        _need(by, "finance.manage")
        pay = record_manual_payment(customer=customer, amount=Decimal(amount or price), method=method, reference=reference,
                                    purpose="renewal", subscription=sub, recorded_by=by)
        return {"method": method, "payment": pay.id, "status": "completed", "message": f"Payment recorded ({reference}). Service is starting."}
    if method == "mpesa_code":
        _need(by, "customers.manage", "finance.manage")
        code = (mpesa_code or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{8,12}", code):
            raise ValidationError({"mpesa_code": "Enter the M-Pesa code from the customer's SMS, e.g. SGH7K2L9QP."})
        with transaction.atomic():
            pay = Payment.objects.select_for_update().filter(mpesa_receipt__iexact=code).first()
            if not pay:
                raise ValidationError({"mpesa_code": "No M-Pesa payment with this code has reached NetPilot yet. Check the code, or wait a minute and try again."})
            if pay.status != "unmatched" or pay.customer_id:
                raise ValidationError({"mpesa_code": "This M-Pesa payment is already used for another account."})
            if Decimal(pay.amount) < price:
                raise ValidationError({"mpesa_code": f"This payment is KES {pay.amount:,.0f}; the plan costs KES {price:,.0f}."})
            pay.customer, pay.subscription, pay.product, pay.purpose, pay.status = customer, sub, sub.package, "renewal", "completed"
            pay.result_description = f"Matched by {by.email} to {customer.account_number}"[:255]
            pay.save(update_fields=["customer", "subscription", "product", "purpose", "status", "result_description", "updated_at"])
            audit("payment.unmatched_claimed", category="payment", target=pay, actor=by,
                  metadata={"customer": customer.account_number, "receipt": code, "amount": str(pay.amount)})
            transaction.on_commit(lambda: fulfil_payment(pay.pk))
        return {"method": "mpesa_code", "payment": pay.id, "status": "completed", "message": f"M-Pesa payment {code} matched. Service is starting."}
    if method == "balance":
        _need(by, "customers.manage")
        if Decimal(customer.account_balance) < price:
            raise ValidationError({"method": f"Account balance is KES {customer.account_balance:,.0f}; the plan costs KES {price:,.0f}."})
        n = subs.apply_account_balance(customer, max_periods=1)
        if not n:
            raise ValidationError({"method": "The balance couldn't be used for this plan."})
        return {"method": "balance", "status": "completed", "message": f"KES {price:,.0f} taken from the account balance. Service is on."}
    if method == "install_day":
        _need(by, "subscriptions.manage")
        if sub.events.filter(event="installation_day").exists() or customer.subscriptions.filter(events__event="installation_day").exists():
            raise ValidationError({"method": "Installation-day internet was already given to this customer."})
        if sub.status in ("active", "grace"):
            raise ValidationError({"method": "This customer's plan is already running."})
        minutes = max(1, int((_midnight() - timezone.now()).total_seconds() // 60))
        subs.activate_or_extend(sub, minutes=minutes, actor=by)
        sub.refresh_from_db()
        sub.expires_at = _midnight()  # exactly midnight, not a minute either side
        sub.save(update_fields=["expires_at"])
        try:
            from apps.network import provisioning

            provisioning.refresh_paid_time(sub)
        except Exception:  # noqa: BLE001 — RADIUS re-sent by the 2-minute network check
            pass
        subs.log(sub, "installation_day", by, until=str(_midnight()))
        audit("subscription.installation_day", category="subscription", target=sub, actor=by, metadata={"minutes": minutes})
        return {"method": "install_day", "status": "completed",
                "message": "Internet is on until midnight today for the installation. The customer pays to continue."}
    raise ValidationError({"method": "Choose how the customer pays."})


def _hotspot_prompt(customer, product, router, phone, by):
    from apps.hotspot.models import HotspotLocation, HotspotPurchase
    from apps.payments.services import initiate_payment

    loc = HotspotLocation.objects.filter(router=router).first() if router else None
    loc = loc or HotspotLocation.objects.filter(packages=product).first() or HotspotLocation.objects.first()
    if not loc:
        raise ValidationError({"plan": "Add a Wi-Fi location first (Hotspot → Locations)."})
    phone = _phone(phone or customer.user.phone)
    purchase = HotspotPurchase.objects.create(location=loc, product=product, phone=phone, user=customer.user, amount=product.price,
                                              access_token=secrets.token_urlsafe(32))
    pay = initiate_payment(customer=customer, purpose="hotspot", amount=product.price, product=product, phone=phone,
                           hotspot_purchase=purchase, initiated_by=by, description="NetPilot WiFi")
    return {"method": "mpesa", "payment": pay.id, "status": pay.status,
            "message": f"M-Pesa prompt for KES {product.price:,.0f} sent to {phone}. The Wi-Fi code is sent by SMS when they pay."}


# ------------------------------------------------------------------------------------------------ add new user
@transaction.atomic
def add_user(data, by):
    from apps.accounts.models import User
    from apps.catalog.models import Product
    from apps.customers.models import ServiceLocation
    from apps.customers.services import create_customer_for_user
    from apps.network.models import PPPoEAccount, Router
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import log

    _need(by, "customers.create", "customers.manage")
    full = (data.get("full_name") or "").strip()
    if len(full) < 2:
        raise ValidationError({"full_name": "Enter the customer's name."})
    phone = _phone(data.get("phone"))
    if not phone:
        raise ValidationError({"phone": "Enter the customer's phone number."})
    stype = data.get("service_type") or "pppoe"
    if stype not in SERVICE_TYPES:
        raise ValidationError({"service_type": "Choose Hotspot, PPPoE, Static or Others."})
    email = (data.get("email") or "").strip().lower()
    username = (data.get("username") or "").strip() or phone.lstrip("+")
    if not re.fullmatch(r"[A-Za-z0-9._@+-]{3,64}", username):
        raise ValidationError({"username": "Use 3–64 letters, numbers, dots, dashes or underscores."})
    if not data.get("allow_duplicate"):
        dup = duplicates(phone, email, username if stype in ("pppoe", "static") else "")
        if dup:
            raise ValidationError({"duplicate": dup, "message": "A customer with these details already exists."})
    if stype in ("pppoe", "static") and PPPoEAccount.objects.filter(username__iexact=username).exists():
        raise ValidationError({"username": "This username is taken. Choose another."})
    if email and User.objects.filter(email__iexact=email).exists():
        raise ValidationError({"email": "This email belongs to another account."})
    password = (data.get("password") or "").strip() or new_password()
    pppoe_password = (data.get("pppoe_password") or "").strip() or password
    router = Router.objects.filter(pk=data.get("router")).first() if data.get("router") else None
    plan = Product.objects.filter(pk=data.get("plan"), is_active=True).select_related("internet").first() if data.get("plan") else None
    if stype == "static":
        ip = (data.get("ip_address") or "").strip()
        pool = getattr(getattr(plan, "internet", None), "static_ip_range", "") if plan else ""
        if not ip and router and pool:
            free = free_ips(router, limit=1, pool=pool)  # take the next free address from the plan's pool
            ip = free[0] if free else ""
            data = {**data, "ip_address": ip}
        if not ip:
            raise ValidationError({"ip_address": "Static IP customers need an IP address."})
        _check_static_ip(ip)
    if plan:
        want = "hotspot" if stype == "hotspot" else stype
        have = "hotspot" if plan.category == "hotspot" else getattr(getattr(plan, "internet", None), "service_type", "")
        if want != have:
            raise ValidationError({"plan": f"This plan is for {have or 'another service'}, not {want}."})

    first, last = _split_name(full)
    user = User.objects.create_user(email=email or f"{username.lower().replace('@', '.')}.{secrets.token_hex(3)}@customers.netpilot.local",
                                    phone=phone, first_name=first, last_name=last,
                                    role="hotspot_customer" if stype == "hotspot" else "residential_customer")
    user.set_password(password)
    user.save()
    attrs = {str(k).strip()[:60]: str(v).strip()[:200] for k, v in (data.get("attributes") or {}).items() if str(k).strip()}
    customer = create_customer_for_user(user, "hotspot" if stype == "hotspot" else "residential",
                                        status="pending_installation" if stype in ("pppoe", "static") else "active",
                                        notes=(data.get("notes") or "")[:2000], attributes=attrs, sales_agent=by)
    lat, lng = data.get("latitude"), data.get("longitude")
    if data.get("coordinates") and not (lat and lng):
        try:
            lat, lng = [x.strip() for x in str(data["coordinates"]).split(",", 1)]
        except ValueError:
            lat = lng = None
    if data.get("address") or (lat and lng):
        ServiceLocation.objects.create(customer=customer, label="Home", address_line=(data.get("address") or "Pinned on map")[:255],
                                       latitude=Decimal(str(lat)).quantize(Decimal("0.000001")) if lat else None,
                                       longitude=Decimal(str(lng)).quantize(Decimal("0.000001")) if lng else None,
                                       gps_consent=bool(lat and lng))
    _set_groups(phone, data.get("sms_groups") or ([data["sms_group"]] if data.get("sms_group") else []))

    sub, result = None, None
    if plan and stype in ("pppoe", "static"):
        sub = Subscription.objects.create(customer=customer, package=plan, router=router, status="pending")
        acct = PPPoEAccount(subscription=sub, router=router, username=username, profile=plan.internet.profile_name,
                            remote_address=(data.get("ip_address") or None) if stype == "static" else None)
        acct.password = pppoe_password
        acct.save()
        log(sub, "created_by_staff", by, plan=plan.name)
        method = data.get("activate") or "none"
        if method != "none":
            result = pay_for(customer, sub, method, by, phone=data.get("pay_phone") or phone, reference=data.get("reference", ""),
                             amount=data.get("amount"), mpesa_code=data.get("mpesa_code", ""))
    elif plan and stype == "hotspot" and (data.get("activate") or "none") == "mpesa":
        result = _hotspot_prompt(customer, plan, router, data.get("pay_phone") or phone, by)

    welcome = None
    if data.get("send_welcome"):
        welcome = send_message(customer, data.get("welcome_channel") or "sms", welcome_text(customer, username, password, stype), by,
                               code="welcome_details")
    audit("customer.added", category="customer", target=customer, actor=by,
          metadata={"service_type": stype, "plan": getattr(plan, "name", ""), "activate": data.get("activate") or "none"})
    return {"id": customer.id, "account": customer.account_number, "username": username, "password": password,
            "pppoe_password": pppoe_password if stype in ("pppoe", "static") else "", "activation": result,
            "welcome": bool(welcome)}


def welcome_text(customer, username, password, stype):
    from apps.core.models import CompanyProfile

    company = getattr(CompanyProfile.objects.first(), "name", "") or "NetPilot"
    lines = [f"Welcome to {company}, {customer.user.first_name or 'there'}!", f"Account number: {customer.account_number}"]
    if stype in ("pppoe", "static"):
        lines.append(f"Internet login: {username} / password {password}")
    lines.append(f"My account: sign in with {customer.user.phone} and password {password}.")
    lines.append(f"To pay, use account number {customer.account_number}.")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------ messages
def send_message(customer, channel, text, by, code="staff_message"):
    from apps.notifications.models import NotificationDelivery
    from apps.notifications.services import deliver

    _need(by, "customers.manage", "notifications.manage", "customers.create")
    text = (text or "").strip()
    if len(text) < 2:
        raise ValidationError({"text": "Type the message."})
    text = (text.replace("{name}", customer.user.first_name or "").replace("{account}", customer.account_number))[:1000]
    chans = ["sms", "whatsapp"] if channel == "both" else [channel]
    out = []
    for ch in chans:
        if ch not in ("sms", "whatsapp", "email", "telegram"):
            raise ValidationError({"channel": "Choose SMS, WhatsApp, Telegram or email."})
        if ch == "telegram":
            from apps.notifications.telegram import chat_id_for

            dest = chat_id_for(customer.user)
            if not dest:
                raise ValidationError({"channel": "This customer hasn't connected Telegram yet. Send them their Telegram "
                                                  "link first (Send message → Telegram link)."})
        else:
            dest = customer.user.email if ch == "email" else customer.user.phone
        if not dest or dest.endswith(".netpilot.local"):
            raise ValidationError({"channel": f"This customer has no {'email' if ch == 'email' else 'phone number'}."})
        d = NotificationDelivery.objects.create(user=customer.user, channel=ch, code=code, destination=dest,
                                                subject="Message from your internet provider", body=text, status="queued")
        out.append(deliver(d))
    audit("customer.message_sent", category="customer", target=customer, actor=by, metadata={"channels": chans})
    return [{"channel": d.channel, "status": d.status, "error": d.error} for d in out]


# ------------------------------------------------------------------------------------------------ profile
def _usage(customer, sub):
    from apps.hotspot.models import HotspotSession
    from apps.network.models import UsageRecord

    now = timezone.now()
    today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    out = {}
    for key, start in (("today", today), ("week", today - timedelta(days=6)), ("month", today - timedelta(days=29))):
        u = UsageRecord.objects.filter(subscription__customer=customer, period_start__gte=start).aggregate(d=Sum("bytes_in"), up=Sum("bytes_out"))
        h = HotspotSession.objects.filter(Q(phone=customer.user.phone) | Q(voucher__phone=customer.user.phone), started_at__gte=start) \
            .aggregate(a=Sum("bytes_in"), b=Sum("bytes_out")) if customer.user.phone else {"a": 0, "b": 0}
        down = int(u["d"] or 0) + int(h["b"] or 0)
        up = int(u["up"] or 0) + int(h["a"] or 0)
        out[key] = {"download": down, "upload": up, "total": down + up}
    days = []
    for i in range(29, -1, -1):
        d0 = today - timedelta(days=i)
        u = UsageRecord.objects.filter(subscription__customer=customer, period_start__gte=d0, period_start__lt=d0 + timedelta(days=1)) \
            .aggregate(d=Sum("bytes_in"), up=Sum("bytes_out"))
        days.append({"date": str(d0.date()), "download": int(u["d"] or 0), "upload": int(u["up"] or 0)})
    out["daily"] = days
    return out


def _orders(customer):
    from apps.payments.models import Payment

    rows = []
    for p in (Payment.objects.filter(Q(customer=customer) | Q(hotspot_purchase__user=customer.user))
              .select_related("product", "subscription__pppoe__router", "hotspot_purchase__location__router").order_by("-created_at")[:100]):
        router = getattr(getattr(p.subscription, "pppoe", None), "router", None) if p.subscription_id else None
        if p.hotspot_purchase_id:
            router = p.hotspot_purchase.location.router
        rows.append({"id": p.id, "plan": getattr(p.product, "name", "") or p.get_purpose_display(), "gateway": p.get_method_display(),
                     "router": str(router or ""), "type": p.get_purpose_display(), "price": p.amount, "created_at": p.created_at,
                     "completed_at": p.verified_at if p.status == "completed" else None, "status": p.status,
                     "receipt": p.mpesa_receipt or "", "reference": p.reference})
    return rows


METHOD_OF_EVENT = {"installation_day": "Installation day (until midnight)", "auto_renewed_from_credit": "Credit",
                   "renewed_from_account_balance": "Account balance", "outage_credit": "Outage compensation"}


def _activations(customer):
    from apps.payments.models import Payment
    from apps.subscriptions.models import SubscriptionEvent

    rows = []
    for e in (SubscriptionEvent.objects.filter(subscription__customer=customer,
                                              event__in=("activated", "extended", "installation_day", "renewed_from_account_balance",
                                                         "auto_renewed_from_credit", "outage_credit"))
              .select_related("subscription__package", "actor").order_by("-created_at")[:100]):
        pay_id = (e.detail or {}).get("payment") or (e.detail or {}).get("payment_id")
        pay = Payment.objects.filter(pk=pay_id).first() if str(pay_id or "").isdigit() else None
        sub = e.subscription
        rows.append({"id": e.id, "invoice": (pay.mpesa_receipt or pay.reference) if pay else "—", "username": sub.pppoe_username or customer.account_number,
                     "plan": sub.package.name, "price": pay.amount if pay else sub.package.price, "type": service_type_of(sub),
                     "created_at": e.created_at, "expires_on": (e.detail or {}).get("expires_at") or sub.expires_at,
                     "event": e.event, "method": METHOD_OF_EVENT.get(e.event) or (pay.get_method_display() if pay else
                                                                                   (f"By {e.actor.get_full_name() or e.actor.email}" if e.actor else "—"))})
    return rows


def _messages(customer):
    from apps.notifications.models import NotificationDelivery

    return [{"id": d.id, "when": d.created_at, "channel": d.channel, "to": d.destination, "message": d.body, "status": d.status,
             "error": d.error} for d in NotificationDelivery.objects.filter(user=customer.user).exclude(channel="push").order_by("-created_at")[:200]]


def health(customer, sub, orders, tickets_open):
    """0–100 with plain reasons: how likely this customer is to keep paying — and what to do next."""
    score, reasons, actions = 70, [], []
    paid = [o for o in orders if o["status"] == "completed"]
    failed = [o for o in orders if o["status"] in ("failed", "timeout", "cancelled")]
    if paid:
        score += min(15, len(paid) * 3)
        reasons.append(f"{len(paid)} completed payment(s)")
    else:
        score -= 15
        reasons.append("No payment yet")
        actions.append("Send an M-Pesa prompt or the renew link")
    if len(failed) >= 2:
        score -= 10
        reasons.append(f"{len(failed)} failed payment attempts")
        actions.append("Call to help with payment (wrong PIN, low balance?)")
    if sub and sub.status in ("expired", "suspended"):
        score -= 20
        reasons.append(f"Plan {sub.status}")
        actions.append("Send a reminder with the one-tap renew link")
    elif sub and sub.status == "active" and sub.expires_at and sub.expires_at - timezone.now() < timedelta(days=2):
        reasons.append("Plan ends within 2 days")
        actions.append("Remind them to renew")
    if tickets_open:
        score -= 10 * min(2, tickets_open)
        reasons.append(f"{tickets_open} open support ticket(s)")
        actions.append("Resolve the open ticket")
    if customer.churn_risk:
        score -= int(customer.churn_risk / 5)
    if sub and sub.fup_applied:
        actions.append("They hit their fair-usage limit — offer a bigger plan")
    score = max(0, min(100, score))
    return {"score": score, "level": "good" if score >= 70 else "watch" if score >= 45 else "at risk", "reasons": reasons, "actions": actions}


def profile(customer, by):
    from apps.support.models import Ticket

    _need(by, "customers.view")
    tickets_open = Ticket.objects.filter(customer=customer).exclude(status__in=("resolved", "closed")).count()
    from .services import online_logins

    sub = current_sub(customer)
    acct = getattr(sub, "pppoe", None) if sub else None
    online = {}
    if acct:
        try:
            online = online_logins().get(acct.username, {}) or {}
        except Exception:  # noqa: BLE001
            online = {}
    orders = _orders(customer)
    from apps.payments.wallet import wallet_balance
    from . import fup as fupmod
    from .models import CustomerFup

    cf = CustomerFup.objects.filter(customer=customer).first()
    activations = _activations(customer)
    msgs = _messages(customer)
    timeline = sorted(
        [{"when": o["created_at"], "kind": "payment", "text": f"{o['gateway']} KES {o['price']:,.0f} — {o['status']}"} for o in orders[:30]]
        + [{"when": a["created_at"], "kind": "activation", "text": f"{a['plan']} {('activated' if a['event'] == 'activated' else a['event'].replace('_', ' '))} · {a['method']}"} for a in activations[:30]]
        + [{"when": m["when"], "kind": "message", "text": f"{m['channel'].upper()}: {m['message'][:80]}"} for m in msgs[:30]],
        key=lambda x: x["when"], reverse=True)[:60]
    unpaid = customer.invoices.filter(status__in=("issued", "partially_paid", "overdue")) if hasattr(customer, "invoices") else []
    return {
        "id": customer.id, "name": customer.user.get_full_name() or customer.business_name or str(customer), "account": customer.account_number, "status": customer.status,
        "username": acct.username if acct else customer.account_number, "phone": customer.user.phone,
        "email": "" if customer.user.email.endswith(".netpilot.local") else customer.user.email,
        "service_type": service_type_of(sub), "router": str(getattr(acct, "router", "") or getattr(sub, "router", "") or ""),
        "router_id": getattr(getattr(acct, "router", None) or getattr(sub, "router", None), "id", None),
        "ip_address": online.get("address") or (acct.remote_address if acct else None), "online": bool(online), "uptime": online.get("uptime"),
        "static_ip": acct.remote_address if acct else None,
        "balance": customer.account_balance, "credit": wallet_balance(customer),
        "unpaid_invoices": [{"id": i.id, "number": i.number, "due": i.total - i.amount_paid} for i in unpaid],
        "auto_renew": bool(sub.auto_renew) if sub else False, "created_at": customer.created_at, "last_login": customer.user.last_login,
        "plan": {"id": sub.id, "name": sub.package.name, "product": sub.package_id, "price": sub.package.price, "status": sub.status,
                 "expires_at": sub.expires_at, "fup_applied": sub.fup_applied} if sub else None,
        "attributes": customer.attributes or {}, "notes": customer.notes, "sms_groups": groups_of(customer.user.phone),
        "location": (lambda l: {"address": l.address_line, "latitude": l.latitude, "longitude": l.longitude} if l else None)(customer.locations.first()),
        "orders": orders, "activations": activations, "messages": msgs, "usage": _usage(customer, sub),
        "fup": {"status": fupmod.status(sub) if sub else {"applies": False, "label": "No plan yet"},
                "mode": cf.mode if cf else "follow", "profile": cf.profile_id if cf else None,
                "limit_value": cf.limit_value if cf else None, "unit": cf.unit if cf else "GB", "period": cf.period if cf else "day",
                "switch_plan": cf.switch_plan_id if cf else None},
        "health": health(customer, sub, orders, tickets_open), "timeline": timeline,
        "can": {"manage": is_owner(by) or by.has_code("customers.manage"), "finance": is_owner(by) or by.has_code("finance.manage"),
                "subscriptions": is_owner(by) or by.has_code("subscriptions.manage"), "owner": is_owner(by),
                "custom_plan": is_owner(by) or (by.has_code("catalog.manage") and by.has_code("subscriptions.manage"))},
    }


def reveal_passwords(customer, by):
    _need(by, "customers.manage")
    sub = current_sub(customer)
    acct = getattr(sub, "pppoe", None) if sub else None
    audit("customer.password_viewed", category="security", target=customer, actor=by)
    return {"pppoe_username": acct.username if acct else "", "pppoe_password": acct.password if acct else "",
            "note": "The customer's portal password is never stored readable. Use Edit to set a new one."}


# ------------------------------------------------------------------------------------------------ recharge
def recharge(customer, data, by):
    from apps.catalog.models import Product
    from apps.network.models import PPPoEAccount, Router
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import change_package, log

    plan = Product.objects.filter(pk=data.get("plan"), is_active=True).select_related("internet").first()
    if not plan:
        raise ValidationError({"plan": "Choose a plan."})
    method = data.get("method") or "mpesa"
    router = Router.objects.filter(pk=data.get("router")).first() if data.get("router") else None
    if plan.category == "hotspot":
        if method != "mpesa":
            raise ValidationError({"method": "Wi-Fi plans are paid by M-Pesa (or sell a printed voucher)."})
        return _hotspot_prompt(customer, plan, router, data.get("phone"), by)
    sub = current_sub(customer)
    if sub is None or sub.status == "cancelled":
        sub = Subscription.objects.create(customer=customer, package=plan, router=router, status="pending")
        acct = PPPoEAccount(subscription=sub, router=router, username=(data.get("username") or customer.user.phone.lstrip("+") or customer.account_number),
                            profile=plan.internet.profile_name)
        if PPPoEAccount.objects.filter(username=acct.username).exists():
            acct.username = customer.account_number
        acct.password = new_password(8)
        acct.save()
        log(sub, "created_by_staff", by, plan=plan.name)
    elif sub.package_id != plan.id:
        if sub.status in ("active", "grace"):
            raise ValidationError({"plan": f"{sub.package.name} is still running until {timezone.localtime(sub.expires_at):%d %b %H:%M}. "
                                           "Recharge the same plan, or change plan from the customer's Subscriptions."})
        _need(by, "customers.manage", "subscriptions.manage")
        change_package(sub, plan, actor=by, prorate=False)
    return pay_for(customer, sub, method, by, phone=data.get("phone"), reference=data.get("reference", ""),
                   amount=data.get("amount"), mpesa_code=data.get("mpesa_code", ""))


# ------------------------------------------------------------------------------------------------ custom plan
@transaction.atomic
def custom_plan(customer, data, by):
    """A plan just for this customer: NetPilot creates a private plan (customers can't see or buy it) with the speed,
    price and validity typed in, and puts the customer on it — now if nothing is running, else at the next renewal
    (or now, if asked)."""
    from decimal import Decimal, InvalidOperation

    from django.utils.text import slugify

    from apps.catalog.models import InternetPackage, Product
    from apps.network.models import PPPoEAccount, Router
    from apps.subscriptions.models import ScheduledChange, Subscription
    from apps.subscriptions.services import change_package, log

    if not (is_owner(by) or (by.has_code("catalog.manage") and by.has_code("subscriptions.manage"))):
        raise PermissionDenied("Only the owner, or staff who manage both plans and subscriptions, can give a custom plan.")
    sub = current_sub(customer)
    stype = service_type_of(sub) if sub else (data.get("service_type") or "pppoe")
    if stype not in ("pppoe", "static"):
        raise ValidationError({"service_type": "Custom plans are for home connections (PPPoE or static IP). Wi-Fi customers buy on the sign-in page."})

    def num(key, label, lo, hi):
        try:
            v = Decimal(str(data.get(key, "")).strip())
        except (InvalidOperation, ValueError):
            raise ValidationError({key: f"Enter the {label}."}) from None
        if not (Decimal(lo) <= v <= Decimal(hi)):
            raise ValidationError({key: f"The {label} must be between {lo} and {hi}."})
        return v

    down = num("download_mbps", "download speed (Mbps)", "0.1", "10000")
    up = num("upload_mbps", "upload speed (Mbps)", "0.1", "10000")
    price = num("price", "price (KES)", "1", "1000000")
    days = int(num("days", "number of days", "1", "400"))
    name = (str(data.get("name") or "").strip() or f"{customer.user.get_full_name() or customer.account_number} — {down:g} Mbps")[:120]
    base = getattr(getattr(sub, "package", None), "internet", None)
    router = Router.objects.filter(pk=data.get("router")).first() if data.get("router") else (sub.router if sub else None)
    code = slugify(f"custom-{customer.account_number}-{down:g}mbps")[:33]
    if Product.objects.filter(code=code).exists():
        code = f"{code}-{timezone.now():%H%M%S}"
    p = Product.objects.create(code=code, name=name, category="internet", audience="all", price=price, billing_period="month",
                               duration_minutes=days * 1440, is_active=True, is_public=False, self_purchase=False,
                               description=f"Custom plan for {customer.account_number}.")
    InternetPackage.objects.create(product=p, service_type=stype, download_mbps=down, upload_mbps=up, router=router,
                                   active_pool=getattr(base, "active_pool", "") or "", expired_pool=getattr(base, "expired_pool", "") or "",
                                   static_ip_range=getattr(base, "static_ip_range", "") or "")
    when = data.get("when") or "auto"
    if sub is None or sub.status == "cancelled":
        sub = Subscription.objects.create(customer=customer, package=p, router=router, status="pending")
        acct = PPPoEAccount(subscription=sub, router=router, profile=p.internet.profile_name,
                            username=(customer.user.phone or "").lstrip("+") or customer.account_number)
        if PPPoEAccount.objects.filter(username=acct.username).exists():
            acct.username = customer.account_number
        acct.password = new_password(8)
        acct.save()
        log(sub, "created_by_staff", by, plan=p.name)
        result = "created — use Recharge to collect the first payment and switch it on"
    elif sub.status in ("active", "grace") and when != "now":
        ScheduledChange.objects.filter(subscription=sub, status="scheduled").update(status="cancelled")
        ScheduledChange.objects.create(subscription=sub, new_package=p, effective_at=sub.expires_at, requested_by=by,
                                       note="Custom plan from the next renewal")
        result = f"starts at the next renewal ({timezone.localtime(sub.expires_at):%d %b %Y}); until then {sub.package.name} keeps running"
    else:
        change_package(sub, p, actor=by, prorate=False)
        result = "is now on the plan" + ("" if sub.status in ("active", "grace") else " — use Recharge to collect payment and switch it on")
    audit("customer.custom_plan", category="customer", actor=by, target=customer,
          metadata={"plan": p.name, "price": str(price), "speed": f"{down:g}/{up:g}", "days": days, "when": when})
    return {"plan": {"id": p.id, "name": p.name, "price": str(price), "days": days}, "message": f"{p.name}: {result}."}


# ------------------------------------------------------------------------------------------------ edit
@transaction.atomic
def edit(customer, data, by):
    from apps.accounts.models import User
    from apps.customers.models import ServiceLocation
    from apps.network import provisioning
    from apps.network.models import PPPoEAccount, Router

    _need(by, "customers.manage")
    u = customer.user
    changed = []
    if "full_name" in data and data["full_name"].strip():
        u.first_name, u.last_name = _split_name(data["full_name"])
        changed.append("name")
    if "phone" in data and data["phone"]:
        p = _phone(data["phone"])
        if p != u.phone:
            old = u.phone
            u.phone, u.phone_verified = p, False
            if old:  # move SMS-group membership to the new number
                _set_groups(p, groups_of(old))
                _set_groups(old, [])
            changed.append("phone")
    if "email" in data:
        e = (data["email"] or "").strip().lower()
        if e and e != u.email:
            if User.objects.filter(email__iexact=e).exclude(pk=u.pk).exists():
                raise ValidationError({"email": "This email belongs to another account."})
            u.email = e
            changed.append("email")
    if data.get("password"):
        if len(data["password"]) < 4:
            raise ValidationError({"password": "Use at least 4 characters."})
        u.set_password(data["password"])
        changed.append("password")
    u.save()
    sub = current_sub(customer)
    acct = getattr(sub, "pppoe", None) if sub else None
    resync = False
    if acct:
        if data.get("username") and data["username"] != acct.username:
            new = data["username"].strip()
            if PPPoEAccount.objects.filter(username__iexact=new).exclude(pk=acct.pk).exists():
                raise ValidationError({"username": "This username is taken."})
            old = acct.username
            try:
                from apps.network import mikrotik

                if acct.router:
                    mikrotik.call(acct.router, "remove_ppp_secret", old)
            except Exception:  # noqa: BLE001 — the old login is also blocked by RADIUS/paid-access checks
                pass
            acct.username = new
            changed.append("username")
            resync = True
        if data.get("pppoe_password"):
            acct.password = data["pppoe_password"]
            changed.append("pppoe password")
            resync = True
        if "router" in data and str(data["router"] or "") != str(acct.router_id or ""):
            acct.router = Router.objects.filter(pk=data["router"]).first() if data["router"] else None
            sub.router = acct.router
            sub.save(update_fields=["router"])
            changed.append("router")
            resync = True
        if "ip_address" in data and (data["ip_address"] or None) != acct.remote_address:
            ip = (data["ip_address"] or "").strip() or None
            if ip:
                _check_static_ip(ip, exclude_acct=acct)
            acct.remote_address = ip
            changed.append("IP address")
            resync = True
        acct.save()
    if "sms_groups" in data:
        _set_groups(u.phone, data["sms_groups"])
    if "attributes" in data:
        customer.attributes = {str(k).strip()[:60]: str(v).strip()[:200] for k, v in (data["attributes"] or {}).items() if str(k).strip()}
        changed.append("custom details")
    if "notes" in data:
        customer.notes = (data["notes"] or "")[:2000]
    customer.save()
    if "address" in data or "coordinates" in data:
        lat = lng = None
        if data.get("coordinates"):
            try:
                lat, lng = [Decimal(x.strip()).quantize(Decimal("0.000001")) for x in str(data["coordinates"]).split(",", 1)]
            except Exception:  # noqa: BLE001
                raise ValidationError({"coordinates": "Use 'latitude, longitude', e.g. -1.286389, 36.817223."})
        loc = customer.locations.first()
        if loc:
            loc.address_line = (data.get("address") or loc.address_line)[:255]
            loc.latitude, loc.longitude, loc.gps_consent = lat, lng, bool(lat)
            loc.save()
        elif data.get("address") or lat:
            ServiceLocation.objects.create(customer=customer, label="Home", address_line=(data.get("address") or "Pinned on map")[:255],
                                           latitude=lat, longitude=lng, gps_consent=bool(lat))
        changed.append("location")
    sync_msg = None
    if resync and sub and sub.status in ("active", "grace"):
        try:
            provisioning.provision(sub)
            sync_msg = "Router updated."
        except Exception as exc:  # noqa: BLE001
            sync_msg = f"Saved. The router will be updated when it's reachable ({str(exc)[:80]})."
    audit("customer.edited", category="customer", target=customer, actor=by, metadata={"changed": changed})
    return {"changed": changed, "router": sync_msg}


# ------------------------------------------------------------------------------------------------ sync / traffic
def sync(customer, by):
    """Send this customer's login, speed and on/off state to the router again (after a router reset or a change
    made directly on the router). A customer who hasn't paid is switched OFF, never on."""
    from apps.network import provisioning

    _need(by, "customers.manage", "network.manage")
    sub = current_sub(customer)
    if not sub or not getattr(sub, "pppoe", None):
        raise ValidationError("This customer has no home internet login to sync.")
    try:
        if sub.status in ("active", "grace"):
            job = provisioning.provision(sub)
            msg = "Login, speed and access sent to the router."
        else:
            job = provisioning.set_access(sub, False, "suspend")
            msg = "The plan isn't paid, so the login was switched off on the router."
    except Exception as exc:  # noqa: BLE001
        raise ValidationError(f"The router couldn't be updated: {str(exc)[:160]}")
    audit("customer.synced", category="network", target=customer, actor=by)
    return {"message": msg, "status": getattr(job, "status", "")}


def traffic(customer):
    """Live speed of this customer's connection, read from the router (bits per second)."""
    from apps.network import mikrotik

    sub = current_sub(customer)
    acct = getattr(sub, "pppoe", None) if sub else None
    if not acct or not acct.router:
        return {"online": False, "message": "No home internet login on a router."}
    name = f"<pppoe-{acct.username}>"
    try:
        for q in mikrotik.call(acct.router, "read_path", "queue/simple") or []:
            if q.get("name") in (name, acct.username) or acct.username in str(q.get("target", "")):
                up, down = (str(q.get("rate", "0/0")).split("/") + ["0"])[:2]
                return {"online": True, "upload_bps": int(float(up or 0)), "download_bps": int(float(down or 0)), "source": "queue",
                        "simulated": bool(q.get("simulated")), "at": timezone.now()}
        for i in mikrotik.call(acct.router, "read_path", "interface") or []:
            if i.get("name") == name:
                return {"online": True, "rx_bytes": int(i.get("rx-byte") or 0), "tx_bytes": int(i.get("tx-byte") or 0), "source": "counters",
                        "simulated": bool(i.get("simulated")), "at": timezone.now()}
    except Exception as exc:  # noqa: BLE001
        return {"online": False, "message": str(exc)[:160]}
    if mikrotik.client_for(acct.router).simulated:
        import random

        return {"online": True, "upload_bps": random.randint(200_000, 2_000_000), "download_bps": random.randint(1_000_000, 9_000_000),
                "source": "simulated", "simulated": True, "at": timezone.now()}
    return {"online": False, "message": "Not connected right now."}


# ------------------------------------------------------------------------------------------------ FUP
def set_fup(customer, data, by):
    from apps.catalog.models import Product

    from .models import CustomerFup, FupProfile

    _need(by, "customers.manage", "network.manage")
    mode = data.get("mode") or "follow"
    if mode not in ("follow", "profile", "custom"):
        raise ValidationError({"mode": "Choose how fair usage applies."})
    cf, _ = CustomerFup.objects.get_or_create(customer=customer)
    cf.mode, cf.updated_by = mode, by
    if mode == "profile":
        cf.profile = FupProfile.objects.filter(pk=data.get("profile")).first()
        if not cf.profile:
            raise ValidationError({"profile": "Choose a FUP profile."})
    if mode == "custom":
        try:
            cf.limit_value = Decimal(str(data.get("limit_value")))
        except Exception:  # noqa: BLE001
            raise ValidationError({"limit_value": "Enter the limit, e.g. 10."})
        if cf.limit_value <= 0:
            raise ValidationError({"limit_value": "Enter the limit, e.g. 10."})
        cf.unit = data.get("unit") if data.get("unit") in ("MB", "GB", "TB") else "GB"
        cf.period = data.get("period") if data.get("period") in ("day", "7d", "30d") else "day"
        cf.switch_plan = Product.objects.filter(pk=data.get("switch_plan"), category="internet").select_related("internet").first()
        if not cf.switch_plan:
            raise ValidationError({"switch_plan": "Choose the slower plan to switch to when the limit is used up."})
    cf.save()
    audit("customer.fup_set", category="customer", target=customer, actor=by, metadata={"mode": mode})
    sub = current_sub(customer)
    if sub and sub.status == "active":
        from apps.subscriptions.services import check_fair_usage

        try:
            check_fair_usage(sub)  # apply or lift right away
        except Exception:  # noqa: BLE001 — router offline: the 15-minute check does it
            pass
    return {"mode": cf.mode}


# ------------------------------------------------------------------------------------------------ delete
def delete_customer(customer, by):
    """Owner only; never a customer with a running plan, money on account or payment history (kept for the books).
    The account goes to the recycle bin so it can be put back."""
    if not is_owner(by):
        raise PermissionDenied("Only the owner can delete customers.")
    if customer.subscriptions.filter(status__in=("active", "grace")).exists():
        raise ValidationError("This customer's plan is running. Suspend or let it end first.")
    if Decimal(customer.account_balance) > 0:
        raise ValidationError("This customer has money on their account. Refund or use it first.")
    if customer.payments.filter(status="completed").exists():
        raise ValidationError("This customer has payment history, which must be kept. Close the account instead.")
    name = str(customer)
    u = customer.user
    with transaction.atomic():
        customer.delete()
        if u and not u.is_staff:
            u.is_active = False
            u.save(update_fields=["is_active"])
    audit("customer.deleted", category="customer", actor=by, metadata={"customer": name})
    return {"deleted": name}
