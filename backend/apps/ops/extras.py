"""Second batch copied from hotspot billing panels ("Favorites"): automatic messages & reminders, one-tap renew
links, SMS cleaning, voucher printing and bulk actions, CSV import, self-install / replace router, expired-pool
check, lead conversion, cleaning up old accounts, access-point IP refresh."""
import csv
import io
import re
import secrets
import unicodedata
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

from .models import BulkChange, SentReminder
from .services import _norm_phone, is_owner

# ------------------------------------------------------------------------------------------------ automatic messages
# key → (NotificationTemplate code, title, when it's sent, placeholders)
AUTO = [
    ("subscription_expired", "PPPoE/Static expired", "When a home plan ends", "name, package, price, account, renew_link"),
    ("hotspot_expired", "Hotspot expired", "When a Wi-Fi code's time or data runs out (to the phone that bought it)", "code, package"),
    ("renewal_reminder", "Reminder before expiry", "Before a home plan ends — at each reminder day set below", "name, package, price, expires_at, hours, renew_link"),
    ("unpaid_reminder", "Unpaid reminder (after expiry)", "Once, the set number of days after a plan ended without renewal", "name, package, price, days, renew_link"),
    ("subscription_activated", "Recharge / activation (PPPoE/Static)", "When a home plan starts or is renewed", "name, package, expires_at"),
    ("hotspot_access", "Hotspot activation", "When a Wi-Fi code is bought (SMS with the code)", "code, password, duration, package, login_link"),
    ("registration", "Account created", "When a customer account is created", "name, account"),
    ("payment_admin", "Payment notification (to you)", "To staff with payment rights, for every payment received", "amount, name, purpose, receipt"),
    ("payment_confirmation", "Payment thank you", "To the customer when their payment is confirmed", "amount, purpose, receipt"),
    ("hotspot_reconnect", "Hotspot reconnection", "To a Wi-Fi buyer who paid but hasn't connected within 10 minutes", "code, password"),
    ("unknown_payment", "Unknown payment (Till/Paybill)", "To the payer when a payment can't be matched to any account", "amount, phone, receipt"),
    ("hotspot_data_70", "Hotspot data 70% used", "When a Wi-Fi code has used 70% of its data", "code, left"),
    ("hotspot_time_left", "Hotspot time almost up", "10 minutes before a Wi-Fi code's time ends", "code, minutes"),
]
DEFAULT_TEXT = {
    "hotspot_expired": "Your NetPilot Wi-Fi {package} ({code}) has ended. Buy a new package on the Wi-Fi sign-in page.",
    "unpaid_reminder": "Hello {name}, your {package} plan ended {days} days ago and your internet is off. Pay KES {price} to reconnect.",
    "payment_admin": "Payment received: KES {amount} from {name} ({purpose}). Receipt {receipt}.",
    "hotspot_reconnect": "You paid for NetPilot Wi-Fi but haven't connected yet. Open the Wi-Fi sign-in page and enter code {code}.",
    "unknown_payment": "We received KES {amount} ({receipt}) but couldn't match it to an account. Reply with your account number and we'll fix it.",
    "hotspot_data_70": "NetPilot Wi-Fi {code}: 70% of your data is used, {left} left.",
    "hotspot_time_left": "NetPilot Wi-Fi {code}: about {minutes} minutes left. Buy more on the sign-in page to stay online.",
}


def notify_settings():
    from apps.core.models import SystemSetting

    s = SystemSetting.get("ops.notify", {}) or {}
    return {"channel": s.get("channel", "both"), "hotspot": s.get("hotspot", False), "pppoe": s.get("pppoe", True),
            "static": s.get("static", True), "disabled": list(s.get("disabled", ["payment_admin"])),
            "renew_link": s.get("renew_link", True), "renew_text": s.get("renew_text", "Renew now without logging in:"),
            "unpaid_days": int(s.get("unpaid_days", 7) or 0), "hotspot_login_link": s.get("hotspot_login_link", False),
            "hotspot_ip": s.get("hotspot_ip", "10.5.50.1"), "data_reminders": s.get("data_reminders", False),
            "time_reminders": s.get("time_reminders", False),
            # Activation watch (every 15 minutes)
            "watch_never_connected": s.get("watch_never_connected", True), "watch_offline": s.get("watch_offline", True),
            "offline_hours": int(s.get("offline_hours", 24) or 24), "outage_drafts": s.get("outage_drafts", True),
            "auto_renew": s.get("auto_renew", True), "auto_renew_channel": s.get("auto_renew_channel", "whatsapp"),
            "heavy_alert": s.get("heavy_alert", True), "heavy_min_gb": int(s.get("heavy_min_gb", 20) or 20),
            "reminder_days": [h / 24 for h in (SystemSetting.get("subscriptions.reminder_hours", [72, 24, 2]) or [])]}


def code_disabled(code):
    return code in notify_settings()["disabled"]


def product_allowed(sub):
    cfg = notify_settings()
    st = getattr(getattr(getattr(sub, "package", None), "internet", None), "service_type", "pppoe")
    return cfg.get(st if st in ("pppoe", "static", "hotspot") else "pppoe", True)


def text_for(code):
    from apps.notifications.defaults import DEFAULTS
    from apps.notifications.models import NotificationTemplate

    t = NotificationTemplate.objects.filter(code=code, channel="sms", language="en").first()
    if t:
        return t.body
    if code in DEFAULT_TEXT:
        return DEFAULT_TEXT[code]
    return (DEFAULTS.get(code) or DEFAULTS["generic"])["en"][1]


def auto_list():
    cfg = notify_settings()
    return [{"code": c, "title": t, "when": w, "placeholders": [p.strip() for p in ph.split(",")], "text": text_for(c),
             "enabled": c not in cfg["disabled"]} for c, t, w, ph in AUTO]


def save_auto(data, by):
    """Edit the texts and switches. [[name]]-style placeholders are accepted and stored as {name}."""
    from apps.core.models import SystemSetting
    from apps.notifications.models import NotificationTemplate

    known = {c for c, *_ in AUTO}
    cfg = notify_settings()
    disabled = set(cfg["disabled"])
    for m in data.get("messages") or []:
        code = m.get("code")
        if code not in known:
            continue
        if "text" in m:
            body = re.sub(r"\[\[(\w+)\]\]", r"{\1}", str(m["text"] or ""))[:1000]
            NotificationTemplate.objects.update_or_create(code=code, channel="sms", language="en",
                                                          defaults={"body": body, "subject": dict((c, t) for c, t, *_ in AUTO)[code]})
        if "enabled" in m:
            (disabled.discard if m["enabled"] else disabled.add)(code)
    val = {k: cfg[k] for k in ("channel", "hotspot", "pppoe", "static", "renew_link", "renew_text", "unpaid_days",
                               "hotspot_login_link", "hotspot_ip", "data_reminders", "time_reminders", "watch_never_connected",
                               "watch_offline", "offline_hours", "outage_drafts", "auto_renew", "auto_renew_channel", "heavy_alert", "heavy_min_gb")}
    for k in val:
        if k in data:
            val[k] = data[k]
    if val["channel"] not in ("both", "sms", "whatsapp", "none"):
        val["channel"] = "both"
    val["unpaid_days"] = max(0, min(90, int(val["unpaid_days"] or 0)))
    val["offline_hours"] = max(6, min(168, int(val["offline_hours"] or 24)))
    val["heavy_min_gb"] = max(1, min(1000, int(val["heavy_min_gb"] or 20)))
    if val["auto_renew_channel"] not in ("whatsapp", "sms", "telegram"):
        val["auto_renew_channel"] = "whatsapp"
    val["disabled"] = sorted(disabled)
    SystemSetting.objects.update_or_create(key="ops.notify", defaults={"value": val, "category": "notifications"})
    if "reminder_days" in data:
        days = sorted({float(d) for d in data.get("reminder_days") or [] if 0 < float(d) <= 30}, reverse=True)
        SystemSetting.objects.update_or_create(key="subscriptions.reminder_hours",
                                               defaults={"value": [int(d * 24) for d in days], "category": "subscriptions"})
    audit("ops.auto_notifications_saved", category="notifications", actor=by, metadata={"disabled": val["disabled"], "channel": val["channel"]})
    return notify_settings()


def apply_channel_policy(channels):
    pol = notify_settings()["channel"]
    ch = list(channels)
    if pol == "none":
        return [c for c in ch if c not in ("sms", "whatsapp")]
    if pol == "whatsapp":
        return list(dict.fromkeys(["whatsapp" if c == "sms" else c for c in ch]))
    if pol == "sms":
        return [c for c in ch if c != "whatsapp"]
    return ch


SMS_MAP = {"™": "TM", "©": "(c)", "®": "(R)", "€": "EUR", "°": " deg", "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
           "…": "...", "•": "-", " ": " "}


def sms_clean(text):
    """Keep SMS in plain text: symbols and emojis force expensive 70-character Unicode SMS, or get dropped."""
    out = []
    for ch in str(text or ""):
        if ch in SMS_MAP:
            out.append(SMS_MAP[ch])
        elif ord(ch) < 128:
            out.append(ch)
        else:
            base = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()
            out.append(base)  # accented letters keep their letter; emojis disappear
    return re.sub(r"[ \t]{2,}", " ", "".join(out)).strip()


# ------------------------------------------------------------------------------------------------ one-tap renew links
def renew_token(sub):
    return signing.dumps({"s": sub.pk}, salt="np-renew")


def renew_link(sub):
    return f"{settings.PUBLIC_SITE_URL.rstrip('/')}/renew/{renew_token(sub)}"


def sub_from_token(token):
    from apps.subscriptions.models import Subscription

    try:
        data = signing.loads(token, salt="np-renew", max_age=60 * 60 * 24 * 45)
    except signing.BadSignature:
        raise ValidationError("This renew link has expired. Log in or ask us for a new one.")
    sub = Subscription.objects.filter(pk=data.get("s")).select_related("customer__user", "package").first()
    if not sub:
        raise ValidationError("This plan no longer exists.")
    return sub


def with_renew(sub, ctx):
    cfg = notify_settings()
    ctx = dict(ctx)
    ctx["renew_link"] = f"{cfg['renew_text']} {renew_link(sub)}" if cfg["renew_link"] else ""
    return ctx


def renew_pay(token, phone=None):
    from apps.payments.services import initiate_payment

    sub = sub_from_token(token)
    if sub.status == "cancelled":
        raise ValidationError("This plan was cancelled. Please contact us.")
    phone = _norm_phone(phone or sub.customer.user.phone)
    if not phone:
        raise ValidationError({"phone": "Enter the M-Pesa number to pay from."})
    pay = initiate_payment(customer=sub.customer, purpose="renewal", amount=sub.package.price, subscription=sub, phone=phone,
                           description=f"Renew {sub.package.name}")
    return pay


# ------------------------------------------------------------------------------------------------ reminders job
def once(key):
    from django.db import IntegrityError, transaction

    try:
        with transaction.atomic():  # own savepoint: a repeat never breaks the caller's database work
            SentReminder.objects.create(key=key[:120])
        return True
    except IntegrityError:  # already sent
        return False


def run_reminders():
    """Unpaid reminders after expiry, hotspot data/time reminders, reconnect nudges. Each sent once."""
    from apps.hotspot.models import HotspotPurchase, Voucher
    from apps.hotspot.services import bytes_left, bytes_used
    from apps.notifications.providers import send_sms
    from apps.notifications.services import notify, render
    from apps.subscriptions.models import Subscription

    cfg = notify_settings()
    now = timezone.now()
    out = {"unpaid": 0, "data": 0, "time": 0, "reconnect": 0}
    if cfg["unpaid_days"] and not code_disabled("unpaid_reminder"):
        due = now - timedelta(days=cfg["unpaid_days"])
        for s in (Subscription.objects.filter(status__in=("expired", "suspended"), expires_at__lte=due,
                                              expires_at__gte=due - timedelta(days=2), package__category="internet")
                  .select_related("customer__user", "package__internet")[:500]):
            if not product_allowed(s) or not once(f"unpaid:{s.pk}:{s.expires_at:%Y%m%d%H%M}"):
                continue
            notify(s.customer.user, "unpaid_reminder", with_renew(s, {"name": s.customer.user.first_name, "package": s.package.name,
                                                                      "price": s.package.price, "days": cfg["unpaid_days"]}),
                   channels=["in_app", "sms", "push"])
            out["unpaid"] += 1
    if cfg["hotspot"]:
        actives = Voucher.objects.filter(status="active", expires_at__gt=now).exclude(phone="").select_related("product__internet")[:1000]
        for v in actives:
            if cfg["time_reminders"] and not code_disabled("hotspot_time_left") and v.expires_at - now <= timedelta(minutes=10) \
                    and (v.product.service_minutes or 0) >= 60 and once(f"time:{v.pk}"):
                send_sms(v.phone, render("hotspot_time_left", "sms", "en", {"code": v.code, "minutes": max(1, int((v.expires_at - now).total_seconds() // 60))})[1])
                out["time"] += 1
            cap = v.product.internet.cap_bytes() if hasattr(v.product, "internet") else None
            if cfg["data_reminders"] and cap and not code_disabled("hotspot_data_70") and bytes_used(v) >= cap * 0.7 and once(f"data70:{v.pk}"):
                left = bytes_left(v) or 0
                send_sms(v.phone, render("hotspot_data_70", "sms", "en", {"code": v.code, "left": f"{left / 1e9:.1f} GB" if left > 1e9 else f"{left / 1e6:.0f} MB"})[1])
                out["data"] += 1
        if not code_disabled("hotspot_reconnect"):
            for p in (HotspotPurchase.objects.filter(status="paid", voucher__first_used_at__isnull=True,
                                                     created_at__lte=now - timedelta(minutes=10), created_at__gte=now - timedelta(hours=2))
                      .select_related("voucher")[:200]):
                if p.voucher and once(f"reconnect:{p.pk}"):
                    send_sms(p.phone, render("hotspot_reconnect", "sms", "en", {"code": p.voucher.code, "password": p.voucher.password})[1])
                    out["reconnect"] += 1
    return out


def hotspot_activation_text(voucher, location=None):
    from apps.notifications.services import render

    cfg = notify_settings()
    mins = voucher.product.service_minutes
    link = ""
    if cfg["hotspot_login_link"]:
        ip = (cfg["hotspot_ip"] or "10.5.50.1").strip()
        link = f"Tap to connect: http://{ip}/login?username={voucher.code}&password={voucher.password}"
    body = render("hotspot_access", "sms", "en", {"code": voucher.code, "password": voucher.password, "package": voucher.product.name,
                                                  "duration": f"{mins // 60}h{mins % 60:02d}m", "login_link": link})[1]
    if link and link not in body:
        body = f"{body} {link}"
    if "{password}" not in text_for("hotspot_access") and voucher.password not in body:
        body = f"{body} (password {voucher.password})"
    return body


# ------------------------------------------------------------------------------------------------ vouchers: bulk & print
def voucher_bulk(ids, action, by, filters=None):
    from apps.hotspot.models import Voucher
    from apps.hotspot.services import _router_for, cut_off

    qs = Voucher.objects.filter(pk__in=[int(i) for i in ids if str(i).isdigit()][:5000]).select_related("product", "location", "batch")
    if action == "export":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Code", "Password", "Package", "Price", "Status", "Location", "Valid until"])
        for v in qs:
            w.writerow([v.code, v.password, v.product.name, f"{v.product.price:.0f}", v.get_status_display(), getattr(v.location, "name", "Any"),
                        timezone.localtime(v.valid_until).strftime("%Y-%m-%d %H:%M") if v.valid_until else ""])
        audit("hotspot.vouchers_exported", category="hotspot", actor=by, metadata={"count": qs.count()})
        return buf.getvalue()
    if action in ("delete", "delete_all_unused"):
        if not by.has_code("hotspot.manage"):
            raise PermissionDenied()
        if action == "delete_all_unused":  # every unused printed code (optionally one package / location)
            qs = Voucher.objects.filter(batch__isnull=False).select_related("product", "location", "batch")
            f = filters or {}
            if f.get("product"):
                qs = qs.filter(product=f["product"])
            if f.get("location"):
                qs = qs.filter(location=f["location"])
        # Only codes nobody has used: a used or running code is history (payments, sessions) and stays.
        # Agents' codes stay too: the agent paid for them from their float.
        unused = qs.filter(first_used_at__isnull=True, status__in=("available", "sold", "expired", "revoked")).exclude(batch__agent__isnull=False)
        n = 0
        for v in unused:
            if v.provisioned:
                r = _router_for(v)
                if r:
                    try:
                        cut_off(v, r)
                    except Exception:  # noqa: BLE001
                        pass
            if hasattr(v, "hotspotpurchase") and v.hotspotpurchase:
                continue  # paid for by someone: keep it
            v.delete()
            n += 1
        audit("hotspot.vouchers_deleted", category="hotspot", actor=by, metadata={"count": n, "all_unused": action == "delete_all_unused"})
        return n
    if action == "delete_old_used":
        # Owner only. Used printed codes whose time ended over 90 days ago and that nobody paid for online; recent
        # history and anything tied to a payment stays for the books.
        from .services import is_owner

        if not is_owner(by):
            raise PermissionDenied("Only the owner can clear old used codes.")
        cutoff = timezone.now() - timedelta(days=90)
        old = (Voucher.objects.filter(batch__isnull=False, first_used_at__isnull=False, expires_at__lt=cutoff)
               .exclude(status="active").exclude(hotspotpurchase__isnull=False))
        n = old.count()
        old.delete()
        audit("hotspot.vouchers_deleted", category="hotspot", actor=by, metadata={"count": n, "old_used": True})
        return n
    raise ValidationError("Unknown action.")


def printable(params):
    from apps.hotspot.models import Voucher

    qs = Voucher.objects.filter(first_used_at__isnull=True, status__in=("available", "sold")).select_related("product", "batch", "location")
    if params.get("batch"):
        qs = qs.filter(batch=params["batch"])
    else:
        qs = qs.filter(batch__isnull=False)
    if params.get("hide_printed") in ("1", "true", "yes"):
        qs = qs.filter(batch__printed_at__isnull=True)
    if params.get("plan"):
        qs = qs.filter(product=params["plan"])
    if params.get("location"):
        qs = qs.filter(location=params["location"])
    if str(params.get("from_id") or "").isdigit():
        qs = qs.filter(pk__gte=int(params["from_id"]))
    if str(params.get("ids") or ""):
        qs = qs.filter(pk__in=[int(i) for i in str(params["ids"]).split(",") if i.isdigit()])
    limit = min(1000, int(params.get("limit") or 200)) if str(params.get("limit") or "200").isdigit() else 200
    from apps.core.models import CompanyProfile

    from django.conf import settings as dj

    from apps.hotspot.models import HotspotLocation

    co = CompanyProfile.objects.first()
    # The QR on each card opens the Wi-Fi sign-in page with the code filled in (the customer taps Redeem & Connect).
    # Codes for any location use the main hotspot's page.
    default_slug = (HotspotLocation.objects.filter(is_public=True).order_by("pk").values_list("slug", flat=True).first()
                    or HotspotLocation.objects.order_by("pk").values_list("slug", flat=True).first() or "")
    site = dj.PUBLIC_SITE_URL.rstrip("/")

    def scan_url(v):
        slug = v.location.slug if v.location_id else default_slug
        return f"{site}/wifi/{slug}?code={v.code}" if slug else ""

    return {"company": getattr(co, "name", "NetPilot"), "rows": [
        {"id": v.pk, "code": v.code, "password": v.password, "plan": v.product.name, "price": v.product.price,
         "batch": v.batch.name if v.batch else "", "batch_id": v.batch_id, "released": bool(v.batch and v.batch.approved_at),
         "location": getattr(v.location, "name", "Any location"), "valid_until": v.valid_until, "scan_url": scan_url(v)}
        for v in qs.order_by("pk")[:limit]]}


# ------------------------------------------------------------------------------------------------ CSV import
VALIDITY_RE = re.compile(r"(\d+)\s*(month|months|day|days|hr|hrs|hour|hours|min|mins|minute|minutes)", re.I)


def _minutes(text, default_minutes):
    m = VALIDITY_RE.search(str(text or ""))
    if not m:
        return default_minutes
    n, unit = int(m.group(1)), m.group(2).lower()
    return n * (43200 if unit.startswith("month") else 1440 if unit.startswith("day") else 60 if unit.startswith(("hr", "hour")) else 1)


def _speed(text):
    m = re.findall(r"(\d+(?:\.\d+)?)\s*([KMG])", str(text or "").upper())
    if not m:
        return None, None
    conv = lambda v, u: Decimal(v) * {"K": Decimal("0.001"), "M": 1, "G": 1000}[u]  # noqa: E731
    down = conv(*m[0])
    up = conv(*m[1]) if len(m) > 1 else down
    return down, up


def _expiry(text):
    from datetime import datetime

    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M"):
        try:
            return timezone.make_aware(datetime.strptime(str(text).strip(), fmt))
        except (ValueError, TypeError):
            continue
    return None


def csv_import(file, router, service_type, by, default_password="", default_minutes=43200, expiry_mode="validity",
               expiry_date=None, update_existing=False, commit=False):
    """Import customers from a spreadsheet (CSV). Preview first; nothing is saved until commit."""
    from apps.accounts.models import User
    from apps.catalog.models import InternetPackage, Product
    from apps.customers.services import create_customer_for_user
    from apps.network.models import PPPoEAccount
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import log

    text = file.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows, errors = [], []
    owner = is_owner(by)
    for i, raw in enumerate(reader, start=2):
        r = {str(k or "").strip().lower(): str(v or "").strip() for k, v in raw.items()}
        number = r.get("number") or r.get("phone") or ""
        username = re.sub(r"[^A-Za-z0-9._@-]", "", r.get("username") or number)[:60]
        if not username:
            errors.append({"row": i, "error": "No username or number"})
            continue
        stype = (r.get("type") or service_type or "pppoe").lower()
        stype = "hotspot" if stype.startswith("hot") else "pppoe"
        exp = _expiry(r.get("expiry")) if r.get("expiry") else None
        if not exp and expiry_mode == "date" and expiry_date:
            exp = expiry_date
        rows.append({"row": i, "username": username, "name": r.get("name") or username, "number": _norm_phone(number) if number else "",
                     "password": r.get("password") or default_password, "plan": r.get("plan", ""), "speed": r.get("speed", ""),
                     "price": r.get("price", ""), "validity": r.get("validity", ""), "expiry": exp.isoformat() if exp else "",
                     "type": stype, "exists": PPPoEAccount.objects.filter(username=username).exists(),
                     "email": r.get("email", ""), "address": r.get("address", "")})
    for r in rows:
        if not r["password"] and not r["exists"]:
            errors.append({"row": r["row"], "error": "No password and no default password"})
    if not commit:
        return {"rows": rows[:2000], "errors": errors, "will_be_paid": owner and any(r["expiry"] for r in rows),
                "note": "" if owner else "Rows with an expiry date are imported as waiting for payment (only the owner can import paid time)."}
    created = updated = skipped = 0
    with transaction.atomic():
        for r in rows:
            if r["exists"] and not update_existing:
                skipped += 1
                continue
            product = None
            if r["plan"]:
                product = Product.objects.filter(name__iexact=r["plan"], category__in=("internet", "hotspot")).first()
                if not product:
                    down, up = _speed(r["speed"])
                    if not down or not r["price"]:
                        errors.append({"row": r["row"], "error": f"Plan '{r['plan']}' doesn't exist; give speed and price to create it"})
                        continue
                    minutes = _minutes(r["validity"], default_minutes)
                    code = slugify(f"imp-{r['plan']}")[:50] or f"imp-{secrets.token_hex(3)}"
                    if Product.objects.filter(code=code).exists():
                        code = f"{code[:44]}-{secrets.token_hex(2)}"
                    product = Product.objects.create(code=code, name=r["plan"][:120], category="hotspot" if r["type"] == "hotspot" else "internet",
                                                     price=Decimal(re.sub(r"[^\d.]", "", r["price"]) or "0"), duration_minutes=minutes,
                                                     billing_period="month" if minutes >= 43200 else "day", is_active=True)
                    InternetPackage.objects.create(product=product, service_type=r["type"], download_mbps=down, upload_mbps=up)
            acct = PPPoEAccount.objects.filter(username=r["username"]).select_related("subscription__customer__user").first()
            if acct:
                u = acct.subscription.customer.user
                u.first_name = r["name"][:30]
                if r["number"]:
                    u.phone = r["number"]
                u.save()
                if r["password"]:
                    acct.password = r["password"]
                    acct.save()
                updated += 1
                continue
            if r["type"] == "hotspot" or not product:
                # Hotspot buyers and plan-less rows: an account only (no internet until they buy).
                product = product if product and product.category == "internet" else None
            email = (r["email"] or f"{r['username'].lower()}@imported.netpilot.local")[:254]
            user = User.objects.filter(email=email).first() or User.objects.create_user(
                email=email, phone=r["number"], first_name=r["name"][:30], last_name="", role="residential_customer")
            user.set_unusable_password()
            user.save()
            cust = getattr(user, "customer", None) or create_customer_for_user(user, "residential")
            if product:
                paid = owner and bool(r["expiry"])
                exp = timezone.datetime.fromisoformat(r["expiry"]) if paid else None
                sub = Subscription.objects.create(customer=cust, package=product, router=router,
                                                  status="active" if paid and exp > timezone.now() else "awaiting_payment",
                                                  starts_at=timezone.now() if paid else None, expires_at=exp)
                acct = PPPoEAccount(subscription=sub, router=router, username=r["username"],
                                    profile=getattr(getattr(product, "internet", None), "profile_name", "default"))
                acct.password = r["password"]
                acct.save()
                log(sub, "activated" if paid else "imported", actor=by,
                    reason=("Imported from spreadsheet with paid-until date" if paid else "Imported from spreadsheet")[:200])
            created += 1
    audit("ops.csv_import", category="customer", actor=by, metadata={"created": created, "updated": updated, "skipped": skipped})
    return {"created": created, "updated": updated, "skipped": skipped, "errors": errors}


# ------------------------------------------------------------------------------------------------ self install / replace
def install_command(router, by):
    """One line to paste on a fresh MikroTik: it downloads this router's NetPilot setup and runs it (link valid 1 hour)."""
    from apps.network.models import Router

    pw = secrets.token_urlsafe(14)
    Router.objects.filter(pk=router.pk)  # noqa: B018
    router.api_username = router.api_username or "netpilot"
    router.api_password = pw
    router.save(update_fields=["api_username", "_api_password"])
    token = signing.dumps({"r": router.pk, "n": secrets.token_hex(4)}, salt="np-install")
    url = f"{settings.PUBLIC_SITE_URL.rstrip('/')}/api/v1/ops/install/{token}/"
    audit("network.self_install_issued", category="network", target=router, actor=by)
    return {"command": f'/tool fetch url="{url}" dst-path=netpilot.rsc mode=https; /import netpilot.rsc', "expires_in_minutes": 60,
            "device_mode": "/system device-mode update mode=advanced"}


def install_script(token):
    from apps.network.models import Router
    from apps.network.router_setup import core_router_script

    try:
        data = signing.loads(token, salt="np-install", max_age=3600)
    except signing.BadSignature:
        raise PermissionDenied("This install link has expired. Generate a new one in NetPilot.")
    router = Router.objects.get(pk=data["r"])
    script = core_router_script(router)
    secret = (getattr(settings, "RADIUS", {}) or {}).get("NAS_SECRET", "")
    wg_key = getattr(settings, "RADIUS_WG_PUBLIC_KEY", "")
    if secret:
        script = script.replace("<RADIUS-SHARED-SECRET>", secret)
    if wg_key:
        script = script.replace("<RADIUS-SERVER-PUBLIC-KEY>", wg_key)
    script = script.replace("<CHOOSE-A-STRONG-PASSWORD>", router.api_password)
    lines = []
    for line in script.splitlines():
        if re.search(r"<[A-Z][A-Z0-9-]+>", line) and not line.lstrip().startswith("#"):
            lines.append(f"# (skipped until set up in NetPilot) {line}")
        else:
            lines.append(line)
    audit("network.self_install_fetched", category="network", target=router)
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------------------ expired pool check
def expired_check(router):
    """Is anyone who hasn't paid still getting internet through this router? Reads the router live."""
    from apps.hotspot.models import Voucher
    from apps.network import mikrotik
    from apps.network.models import PPPoEAccount

    found = []
    try:
        active = mikrotik.call(router, "active_ppp") or []
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200], "problems": []}
    names = [a.get("name") for a in active if a.get("name")]
    accts = {a.username: a for a in PPPoEAccount.objects.filter(username__in=names).select_related("subscription__customer")}
    for n in names:
        a = accts.get(n)
        if a is None:
            found.append({"who": n, "problem": "Online with a login NetPilot didn't create"})
        elif a.subscription.status not in ("active", "grace"):
            found.append({"who": f"{a.subscription.customer} ({n})", "problem": f"Online with a {a.subscription.status} plan"})
    try:
        hs = mikrotik.call(router, "active_hotspot") or []
        codes = {v.code: v for v in Voucher.objects.filter(code__in=[h.get("user") for h in hs])}
        for h in hs:
            v = codes.get(h.get("user"))
            if v and (v.status in ("expired", "revoked") or (v.expires_at and v.expires_at <= timezone.now())):
                found.append({"who": f"Wi-Fi {v.code} ({h.get('mac')})", "problem": "Code finished but device still online"})
    except Exception:  # noqa: BLE001
        pass
    return {"ok": not found, "problems": found, "checked_logins": len(names)}


def expired_fix(router, by):
    from apps.core.operations import audit_hotspot_routers, audit_router_sessions

    a = audit_router_sessions()
    b = audit_hotspot_routers()
    audit("network.expired_fix", category="network", target=router, actor=by)
    return {"signed_out": a.get("kicked", 0) + b.get("kicked", 0), "after": expired_check(router)}


def expired_pool_script(router):
    host = settings.PUBLIC_SITE_URL.split("://", 1)[-1].split("/")[0].split(":")[0]
    return "\n".join([
        f"# NetPilot: customers whose plan ended reach only the payment page — {router.name}",
        "# RADIUS puts expired logins in the np-expired address list (or set the PPP profile 'np-expired' to add them).",
        f"/ip firewall address-list add list=np-pay-page address={host} comment=NetPilot",
        "/ip firewall filter add chain=forward src-address-list=np-expired protocol=udp dst-port=53 action=accept comment=\"NetPilot expired: DNS\"",
        "/ip firewall filter add chain=forward src-address-list=np-expired dst-address-list=np-pay-page protocol=tcp dst-port=80,443 action=accept comment=\"NetPilot expired: payment page\"",
        "/ip firewall filter add chain=forward src-address-list=np-expired protocol=udp dst-port=443 action=drop comment=\"NetPilot expired: no QUIC (YouTube/TikTok)\"",
        "/ip firewall filter add chain=forward src-address-list=np-expired protocol=tcp dst-port=853 action=drop comment=\"NetPilot expired: no private DNS\"",
        "/ip firewall filter add chain=forward src-address-list=np-expired action=drop comment=\"NetPilot expired: everything else\"",
        f"/ip firewall nat add chain=dstnat src-address-list=np-expired protocol=tcp dst-port=80 action=dst-nat to-addresses=[:resolve {host}] to-ports=80 comment=\"NetPilot expired: open the payment page\"",
        "# Order matters: these rules must sit ABOVE any general 'accept forward' rule.",
    ]) + "\n"


# ------------------------------------------------------------------------------------------------ leads, clean-up, APs
def convert_lead(lead, by):
    from apps.accounts.models import User
    from apps.customers.models import ServiceLocation
    from apps.customers.services import create_customer_for_user

    if lead.converted_customer_id:
        return lead.converted_customer
    phone = _norm_phone(lead.phone)
    email = lead.email or f"lead{lead.pk}.{phone or 'x'}@leads.netpilot.local"
    user = User.objects.filter(email=email).first() or User.objects.create_user(
        email=email, phone=phone, first_name=lead.name.split(" ")[0][:30], last_name=" ".join(lead.name.split(" ")[1:])[:30],
        role="business_customer" if lead.business_name else "residential_customer")
    user.set_unusable_password()
    user.save()
    cust = getattr(user, "customer", None) or create_customer_for_user(user, "business" if lead.business_name else "residential",
                                                                        business_name=lead.business_name)
    if lead.address:
        ServiceLocation.objects.get_or_create(customer=cust, address_line=lead.address[:255],
                                              defaults={"latitude": lead.latitude, "longitude": lead.longitude})
    lead.converted_customer, lead.stage = cust, "won"
    lead.save(update_fields=["converted_customer", "stage", "updated_at"])
    audit("sales.lead_converted", category="customer", target=lead, actor=by, metadata={"customer": cust.pk})
    return cust


def cleanup_candidates(criteria, service_type="", router=None, older_days=90):
    from apps.customers.models import Customer

    cutoff = timezone.now() - timedelta(days=max(30, int(older_days or 90)))
    qs = Customer.objects.filter(user__is_staff=False, created_at__lt=cutoff).exclude(subscriptions__status__in=("active", "grace"))
    if criteria == "expired":
        qs = qs.filter(subscriptions__status__in=("expired", "suspended", "cancelled"), subscriptions__expires_at__lt=cutoff)
    else:  # never had a running plan
        qs = qs.exclude(subscriptions__status__in=("expired", "suspended")).filter(payments__isnull=True)
    if service_type in ("pppoe", "static", "hotspot"):
        qs = qs.filter(subscriptions__package__internet__service_type=service_type)
    if router:  # PPPoE login on that router, or a hotspot/static plan set for it
        qs = qs.filter(Q(subscriptions__pppoe__router=router) | Q(subscriptions__router=router))
    qs = qs.exclude(account_balance__gt=0).distinct()
    return qs


def cleanup_accounts(criteria, service_type, router, older_days, by, commit=False):
    """Remove old accounts in bulk (owner only). Each one goes to the recycle bin so it can be put back."""
    if not is_owner(by):
        raise PermissionDenied("Only the owner can delete accounts in bulk.")
    qs = cleanup_candidates(criteria, service_type, router, older_days)
    total = qs.count()
    picked = list(qs.prefetch_related("subscriptions__package")[:500])
    rows = []
    for c in picked:
        last = max(c.subscriptions.all(), key=lambda x: x.expires_at or x.created_at, default=None)
        rows.append({"id": c.pk, "customer": str(c), "account": c.account_number, "created_at": c.created_at,
                     "last_plan": last.package.name if last else "", "last_expired": last.expires_at if last else None,
                     "has_payments": c.payments.exists()})
    if not commit:
        return {"count": len(rows), "total": total, "rows": rows}
    from apps.subscriptions.services import _network

    n = 0
    for c in picked:
        try:
            for sub in c.subscriptions.filter(status__in=("suspended", "expired")):
                _network(sub, "deprovision")  # take any leftover login off the router first
            with transaction.atomic():
                u = c.user
                c.delete()
                if u and not u.is_staff:
                    u.is_active = False
                    u.save(update_fields=["is_active"])
            n += 1
        except Exception:  # noqa: BLE001 — has payments/invoices that must be kept
            continue
    BulkChange.objects.create(kind="mass_delete", filters={"criteria": criteria, "service_type": service_type or "", "router": router,
                                                           "older_days": older_days}, params={},
                              reason=f"Mass delete: {criteria}, {older_days}+ days", affected=n, details=[r["id"] for r in rows][:500], by=by)
    audit("ops.accounts_cleaned", category="customer", actor=by, metadata={"criteria": criteria, "removed": n})
    return {"removed": n, "kept_because_of_history": len(rows) - n}


def refresh_ap_ips():
    from apps.network import mikrotik
    from apps.network.models import AccessPoint, Router

    n = 0
    for r in Router.objects.filter(access_points__isnull=False).distinct():
        try:
            leases = {str(l.get("mac") or l.get("mac-address") or "").upper(): l.get("address") for l in mikrotik.call(r, "dhcp_leases") or []}
        except Exception:  # noqa: BLE001
            continue
        for ap in AccessPoint.objects.filter(router=r).exclude(mac_address=""):
            ip = leases.get(ap.mac_address.upper().replace("-", ":"))
            if ip and ip != ap.ip_address:
                ap.ip_address = ip
                ap.save(update_fields=["ip_address", "updated_at"])
                n += 1
    return n


def correct_binding(code_or_mac, new_mac, by):
    """A TV pass bound to the wrong device: find it by the M-Pesa code (or the wrong MAC) and move it."""
    from apps.network import mikrotik

    from .models import DeviceBinding
    from .services import _norm_mac

    new = _norm_mac(new_mac)
    if not new:
        raise ValidationError({"new_mac": "Enter the correct MAC address."})
    key = str(code_or_mac or "").strip()
    b = (DeviceBinding.objects.filter(payment__mpesa_receipt__iexact=key, status="active").first()
         or DeviceBinding.objects.filter(mac_address=_norm_mac(key), status="active").first())
    if not b:
        raise ValidationError("No running pass found for that M-Pesa code or MAC.")
    old = b.mac_address
    if b.location.router:
        try:
            mikrotik.call(b.location.router, "remove_ip_binding", old)
            mikrotik.call(b.location.router, "add_ip_binding", new, f"NetPilot device pass {b.pk}")
        except Exception:  # noqa: BLE001 — sync_bindings retries
            b.on_router = False
    b.mac_address = new
    b.save(update_fields=["mac_address", "on_router", "updated_at"])
    audit("ops.device_pass_mac_corrected", category="network", target=b, actor=by, metadata={"from": old, "to": new})
    return b
