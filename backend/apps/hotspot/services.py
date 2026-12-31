import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.audit import audit

from .models import HotspotPurchase, HotspotSession, Voucher, VoucherBatch

logger = logging.getLogger("netpilot.hotspot")


def _limit_uptime(minutes):
    d, rem = divmod(minutes, 1440)
    h, m = divmod(rem, 60)
    return f"{d}d{h:02d}:{m:02d}:00" if d else f"{h:02d}:{m:02d}:00"


def bytes_used(voucher):
    from django.db.models import Sum

    agg = voucher.sessions.aggregate(i=Sum("bytes_in"), o=Sum("bytes_out"))
    return int((agg["i"] or 0) + (agg["o"] or 0))


def bytes_left(voucher):
    """Data still available on a voucher (None = no data cap). Reconnecting never resets a bundle."""
    if getattr(voucher, "social_only", False):
        return None  # social bundle after its data: only the chosen apps, no data limit, until the time ends
    cap = voucher.product.internet.cap_bytes() if hasattr(voucher.product, "internet") else None
    if not cap:
        return None
    return max(1024 * 1024, cap - bytes_used(voucher))


OWNER_ROLES = ("super_admin", "isp_owner")


def is_free_code(voucher):
    """A code handed out as free guest time (never paid for)."""
    return voucher.sessions.filter(is_free_access=True).exists()


def batch_released(voucher):
    return not voucher.batch_id or voucher.batch.approved_at is not None


def access_deadline(voucher):
    """The latest moment this code may ever be online: its time-up moment once started, otherwise the last day it
    may be started plus its package time. RADIUS refuses logins after it and cuts live sessions there."""
    if voucher.expires_at:
        return voucher.expires_at
    if voucher.valid_until:
        return voucher.valid_until + timedelta(minutes=voucher.product.service_minutes)
    return None


def provision_voucher(voucher, location, seconds=None, devices=None):
    """Create the hotspot user on the location's router (or RADIUS) — username=code.

    seconds: time left on the voucher. RADIUS logins get exactly that as their session timeout, so reconnecting
    never grants a fresh full package.
    """
    from apps.network import mikrotik, radius

    pkg = getattr(voucher.product, "internet", None)
    if not pkg or not location or not location.router:
        return {"skipped": "no router/profile"}
    router = location.router
    minutes = voucher.product.service_minutes
    if devices is None and voucher.pk and is_free_code(voucher):
        devices = 1  # free guest time is for one device only, whatever the package allows
    package_devices = pkg.max_devices or location.max_devices_per_voucher
    shared = devices or package_devices
    social = bool(getattr(voucher, "social_only", False) and pkg.social_apps)
    speed = pkg
    if getattr(voucher, "fup_slowed", False) and pkg.fup_profile_id:
        slow = getattr(pkg.fup_profile.switch_plan, "internet", None)
        speed = slow or pkg  # hotspot FUP: the FUP plan's speed until the period starts afresh
    rate = speed.rate_limit()
    if pkg.time_limit_minutes and pkg.limit_type in ("time", "both"):
        # Online-time limit inside the validity (e.g. 1 hour of use within 3 hours)
        cap = pkg.time_limit_minutes * 60
        seconds = cap if seconds is None else min(int(seconds), cap)
    use_radius = router.provisioning_method == "radius" and (pkg.radius_plan or not router.api_username)
    if use_radius:
        radius.upsert_user(voucher.code, voucher.password, pkg.profile_name, rate, service="hotspot",
                           session_timeout=max(60, int(seconds if seconds is not None else minutes * 60)),
                           total_bytes=bytes_left(voucher), simultaneous_use=shared,
                           nas_identifier=router.identity or "", access_until=access_deadline(voucher),
                           address_list="np-social" if social else None)
        result = {"radius": True}
    else:
        profile = pkg.profile_name
        if shared != package_devices:
            profile = f"{pkg.profile_name}-{shared}dev"  # own profile so the package's device count isn't changed
        if speed is not pkg:
            profile = f"{pkg.profile_name}-fup"
        if social:
            profile = f"{pkg.profile_name}-social"
            mikrotik.call(router, "ensure_hotspot_profile", profile, rate, shared, "np-social")
        else:
            mikrotik.call(router, "ensure_hotspot_profile", profile, rate, shared)
        limit_minutes = max(1, (int(seconds) + 59) // 60) if seconds is not None else minutes
        result = mikrotik.call(router, "upsert_hotspot_user", voucher.code, voucher.password, profile,
                               _limit_uptime(limit_minutes), f"NetPilot voucher {voucher.code}", limit_bytes=bytes_left(voucher))
    voucher.provisioned = True
    voucher.applied_rate = rate
    voucher.save(update_fields=["provisioned", "applied_rate"])
    return result


def reconcile_vouchers(limit=300):
    """Keep routers/RADIUS in step with NetPilot for Wi-Fi codes (runs with the 3-minute usage sync).

    - codes paid for while the venue router was offline are sent to it once it's reachable again;
    - codes whose package speed was edited get the new speed;
    - codes moved to another router (venue re-pointed, router renamed) are re-sent there."""
    now = timezone.now()
    fixed = failed = 0
    qs = (Voucher.objects.filter(status__in=("sold", "active"), location__router__isnull=False)
          .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
          .select_related("product__internet", "location__router").order_by("-created_at"))
    for v in qs[:limit * 5]:
        pkg = getattr(v.product, "internet", None)
        if not pkg:
            continue
        expected = pkg.rate_limit()
        if v.fup_slowed and pkg.fup_profile_id and getattr(pkg.fup_profile.switch_plan, "internet", None):
            expected = pkg.fup_profile.switch_plan.internet.rate_limit()
        if v.provisioned and v.applied_rate == expected:
            continue
        if not v.provisioned and v.status == "sold" and v.created_at < now - timedelta(days=8):
            continue  # old unsold-looking stock; expire_vouchers handles it
        secs = int((v.expires_at - now).total_seconds()) if v.expires_at else None
        try:
            provision_voucher(v, v.location, seconds=secs)
            fixed += 1
        except Exception as exc:  # noqa: BLE001 — router still offline; next run tries again
            failed += 1
            logger.info("Hotspot code %s still waiting for router %s: %s", v.code, v.location.router, exc)
        if fixed + failed >= limit:
            break
    return {"sent": fixed, "waiting": failed}


def mark_router_changed(router):
    """A venue router was renamed or swapped: its codes must be sent again (RADIUS venue lock uses the name)."""
    return Voucher.objects.filter(location__router=router, status__in=("sold", "active"), provisioned=True).update(provisioned=False)


def sync_failed_purchases(payment=None):
    """A Wi-Fi payment that failed, was cancelled or timed out closes its purchase, so the guest can try again
    and the admin pages don't show it as waiting forever."""
    from apps.payments.models import Payment

    bad = ("failed", "cancelled", "timeout")
    if payment is not None:
        if payment.hotspot_purchase_id and payment.status in bad:
            HotspotPurchase.objects.filter(pk=payment.hotspot_purchase_id, status="pending").update(status="failed")
        return
    stale = HotspotPurchase.objects.filter(status="pending", created_at__lt=timezone.now() - timedelta(minutes=5))
    for p in stale[:1000]:
        statuses = set(Payment.objects.filter(hotspot_purchase=p).values_list("status", flat=True))
        if statuses and statuses <= set(bad):
            HotspotPurchase.objects.filter(pk=p.pk, status="pending").update(status="failed")


@transaction.atomic
def generate_batch(product, quantity, created_by, location=None, valid_days=90, name="", prefix="", length=8,
                   code_format="upper", release=None, auto_rule=None):
    """Make printed codes. Codes come from the secure random generator in the chosen format and are at least as long
    as the format needs to be unguessable. Unless the owner makes them (or an owner-approved auto-refill rule),
    they don't work until finance releases them."""
    if product.category != "hotspot":
        raise ValidationError("Vouchers can only be generated for hotspot products.")
    if not 1 <= quantity <= 5000:
        raise ValidationError("Quantity must be 1–5000.")
    import re as _re

    if code_format not in Voucher.ALPHABETS:
        code_format = "upper"
    keep = "0-9" if code_format == "numbers" else "A-Za-z0-9"
    prefix = _re.sub(rf"[^{keep}]", "", str(prefix or ""))[:6]
    if code_format == "upper":
        prefix = prefix.upper()
    elif code_format == "lower":
        prefix = prefix.lower()
    length = max(Voucher.MIN_LENGTH[code_format], min(16 - len(prefix), int(length or 8)))
    owner = created_by is None or getattr(created_by, "role", "") in OWNER_ROLES
    released = owner if release is None else bool(release)
    batch = VoucherBatch.objects.create(name=name or f"{product.name} ×{quantity}", product=product, location=location,
                                        quantity=quantity, created_by=created_by,
                                        valid_until=timezone.now() + timedelta(days=valid_days),
                                        approved_by=created_by if released else None,
                                        approved_at=timezone.now() if released else None, prefix=prefix,
                                        code_format=code_format, auto_rule=auto_rule)
    codes, lowered = [], set()
    while len(codes) < quantity:
        c = prefix + Voucher.new_code(code_format, length)
        if c.lower() in lowered:
            continue
        if Voucher.objects.filter(code__iexact=c).exists():  # unique even ignoring upper/lower case
            continue
        lowered.add(c.lower())
        codes.append(c)
    Voucher.objects.bulk_create([Voucher(code=c, password=Voucher.new_code("upper", 6), product=product, batch=batch, location=location,
                                         valid_until=batch.valid_until) for c in codes])
    audit("hotspot.voucher_batch", target=batch, actor=created_by,
          metadata={"quantity": quantity, "package": product.name, "value": str(product.price * quantity),
                    "released": released, "format": code_format, "length": len(prefix) + length, "automatic": bool(auto_rule)})
    if not released:
        from apps.notifications.services import notify_staff

        who = f"Automatic refill ({auto_rule})" if auto_rule else str(created_by)
        notify_staff("finance.vouchers", "generic", {
            "title": "Wi-Fi codes waiting for release",
            "body": f"{who} made {quantity} × {product.name} codes (worth KES {product.price * quantity:,.0f}). "
                    "They don't work until you release them in Hotspot → Vouchers."})
    return batch


def release_batch(batch, by):
    """Owner/finance releases printed codes for sale. The person who made them can't release them."""
    if batch.approved_at:
        return batch
    if not by.has_code("finance.vouchers"):
        raise ValidationError("Only the owner or finance can release voucher codes.")
    if batch.created_by_id == by.pk and by.role not in OWNER_ROLES:
        raise ValidationError("Someone else must release codes you made.")
    batch.approved_by, batch.approved_at = by, timezone.now()
    batch.save(update_fields=["approved_by", "approved_at"])
    audit("hotspot.voucher_batch_released", target=batch, actor=by,
          metadata={"quantity": batch.quantity, "value": str(batch.product.price * batch.quantity)})
    return batch


@transaction.atomic
def fulfil_purchase(purchase: HotspotPurchase, payment):
    if purchase.status == "paid" and purchase.voucher_id:
        return purchase.voucher
    v = Voucher.objects.create(code=Voucher.new_code(), password=Voucher.new_code()[:6], product=purchase.product,
                               location=purchase.location, status="sold", phone=purchase.phone, user=purchase.user,
                               valid_until=timezone.now() + timedelta(days=7))
    purchase.voucher, purchase.status = v, "paid"
    purchase.save(update_fields=["voucher", "status"])
    tv = None
    if purchase.tv_mac and purchase.product.tv_combo:
        # TV + phone combo: the TV is connected now and the phone's time starts now too, so both end together.
        from apps.ops.models import DeviceBinding
        from apps.ops.services import start_binding

        start_clock(v, timezone.now())
        v.save()
        tv = DeviceBinding.objects.create(location=purchase.location, mac_address=purchase.tv_mac, name="TV (combo)",
                                          phone=purchase.phone, product=purchase.product, payment=payment)
        start_binding(tv)
        if tv.expires_at and v.expires_at and tv.expires_at != v.expires_at:
            DeviceBinding.objects.filter(pk=tv.pk).update(expires_at=v.expires_at)
    try:
        secs = int((v.expires_at - timezone.now()).total_seconds()) if v.expires_at else None
        provision_voucher(v, purchase.location, seconds=secs)
    except Exception as exc:  # noqa: BLE001 — voucher still valid; provisioning retried at login
        audit("hotspot.provision_failed", target=v, metadata={"error": str(exc)})
    from apps.notifications.providers import send_sms

    try:
        from apps.ops.extras import code_disabled, hotspot_activation_text, notify_settings

        if notify_settings()["hotspot"] and not code_disabled("hotspot_access"):
            send_sms(purchase.phone, hotspot_activation_text(v, purchase.location))
    except Exception:  # noqa: BLE001
        pass
    if purchase.location.partner_id:
        from apps.partners.services import record_hotspot_commission

        record_hotspot_commission(purchase, payment)
    return v


class WrongCode(ValidationError):
    """A code that doesn't exist (or no longer works): counted against the device trying it."""


class TooManyDevices(ValidationError):
    """The code is already on as many devices as it allows. Noted outside the sign-in transaction (which is undone)
    so codes that keep getting extra devices are spotted as shared."""

    def __init__(self, detail, voucher, mac=""):
        super().__init__(detail)
        self.voucher, self.mac = voucher, mac


GUESS_LIMIT = 5            # wrong codes in a row from one device…
GUESS_LOCK_SECONDS = 900   # …locks it out for 15 minutes
VENUE_ALERT_AT = 30        # wrong codes at one venue in an hour → staff are told someone may be guessing


def _guess_keys(location, mac, ip):
    keys = []
    if mac:
        keys.append(f"np-vguess:mac:{mac.upper()}")
    if ip:
        keys.append(f"np-vguess:ip:{location.id}:{ip}")
    return keys


def guess_locked(location, mac="", ip=None):
    from django.core.cache import cache

    return any((cache.get(k) or 0) >= GUESS_LIMIT for k in _guess_keys(location, mac, ip))


def record_wrong_code(location, mac, ip):
    from django.core.cache import cache

    for k in _guess_keys(location, mac, ip):
        cache.add(k, 0, GUESS_LOCK_SECONDS)
        try:
            n = cache.incr(k)
        except ValueError:
            cache.set(k, 1, GUESS_LOCK_SECONDS)
            n = 1
        if n == GUESS_LIMIT:
            audit("hotspot.code_guessing_locked", target=location, metadata={"device": k.split(":", 2)[-1]})
    vk = f"np-vguess:venue:{location.id}"
    cache.add(vk, 0, 3600)
    try:
        venue = cache.incr(vk)
    except ValueError:
        cache.set(vk, 1, 3600)
        venue = 1
    if venue == VENUE_ALERT_AT:
        from apps.notifications.services import notify_staff

        notify_staff("hotspot.view", "generic", {"title": f"Many wrong Wi-Fi codes at {location.name}",
                                                  "body": f"{VENUE_ALERT_AT} wrong codes were typed there in the last hour — someone may be guessing. "
                                                          "Guessing devices are locked out automatically; check the Block list."})


@transaction.atomic
def voucher_login(code, location, mac="", ip=None, phone=""):
    if guess_locked(location, mac, ip):
        raise ValidationError({"code": "Too many wrong codes from this device. Wait 15 minutes and try again."})
    typed = (code or "").strip()
    v = (Voucher.objects.select_for_update().filter(code=typed).first()
         or Voucher.objects.select_for_update().filter(code__iexact=typed).first())  # codes can be typed in any case
    now = timezone.now()
    if not v or v.status in ("revoked", "expired"):
        raise WrongCode({"code": "Invalid or expired voucher."})
    if v.location_id and v.location_id != location.id:
        raise ValidationError({"code": "This voucher is for a different location."})
    if not batch_released(v):
        raise ValidationError({"code": "This voucher hasn't been released for sale yet. Ask the seller."})
    if v.valid_until and not v.first_used_at and now > v.valid_until:
        v.status = "expired"
        v.save(update_fields=["status"])
        raise ValidationError({"code": "This voucher has expired."})
    if v.expires_at and now >= v.expires_at:
        v.status = "expired"
        v.save(update_fields=["status"])
        raise ValidationError({"code": "Voucher time is used up."})
    pkg = getattr(v.product, "internet", None)
    max_dev = (pkg.max_devices if pkg and pkg.max_devices else location.max_devices_per_voucher)
    free = is_free_code(v)
    if free:
        max_dev = 1  # free guest time can't be shared with other phones
    active = HotspotSession.objects.filter(voucher=v, status="active").exclude(mac_address=mac)
    if active.count() >= max_dev:
        raise TooManyDevices({"code": f"Device limit reached: this code is already in use on {max_dev} "
                                      f"{'phone' if max_dev == 1 else 'devices'}. To use it here instead, tap "
                                      "\u201cMove my plan here\u201d."}, v, mac)
    if not v.first_used_at:
        v.first_used_at = now
        v.expires_at = now + timedelta(minutes=v.product.service_minutes)
    v.status = "active"
    v.save()
    remaining = int((v.expires_at - now).total_seconds())
    if not v.provisioned or (location.router and location.router.provisioning_method == "radius"):
        provision_voucher(v, location, seconds=remaining)  # RADIUS: session limited to the time actually left
    session, _ = HotspotSession.objects.update_or_create(
        voucher=v, mac_address=mac, status="active",
        defaults={"location": location, "phone": phone or v.phone, "ip_address": ip, "started_at": now,
                  "expires_at": v.expires_at, "is_free_access": free})
    return {"username": v.code, "password": v.password, "expires_at": v.expires_at, "session_id": session.id,
            "login_url": location.login_url, "remaining_seconds": int((v.expires_at - now).total_seconds())}


def cut_off(voucher, router):
    """Stop a voucher working on the venue's router: delete the login and kick any device still online.

    RADIUS venues: the RADIUS login is deleted (required, or the customer could sign in again) and the active session
    is kicked through the router API when that's configured. Router-API venues: the hotspot user and active session
    are removed on the router. Raises if the required step fails, so the caller retries.
    """
    from apps.network import mikrotik, radius

    if router.provisioning_method == "radius":
        radius.delete_user(voucher.code)
        try:
            mikrotik.call(router, "remove_hotspot_user", voucher.code)
        except Exception:  # noqa: BLE001 — RADIUS refuses re-login; the router's own session timeout ends the session
            logger.info("Hotspot %s: RADIUS login removed; router API kick skipped", voucher.code)
    else:
        mikrotik.call(router, "remove_hotspot_user", voucher.code)


def expire_sessions():
    """Every minute: end sessions whose time is up and disconnect them on the router.

    Time runs from first login (wall clock). The router also enforces the package time on its own (limit-uptime /
    Session-Timeout), so customers are cut off even if NetPilot can't reach the router; when the router can't be
    reached, the session stays open here and the disconnect is retried on the next run.
    """
    now = timezone.now()
    n = 0
    done = set()
    for s in HotspotSession.objects.filter(status="active", expires_at__lte=now).select_related("voucher", "location__router"):
        v, router = s.voucher, s.location.router
        if v and router and v.pk not in done:
            try:
                cut_off(v, router)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Hotspot %s: couldn't disconnect on %s yet (%s); will retry", v.code, router, exc)
                continue
            done.add(v.pk)
        s.status, s.ended_at, s.end_reason = "expired", now, "time_up"
        s.save(update_fields=["status", "ended_at", "end_reason"])
        n += 1
        if v and v.expires_at and v.expires_at <= now and v.status != "expired":
            v.status = "expired"
            v.save(update_fields=["status"])
            _tell_expired(v)
    return n + expire_vouchers(done)


def _tell_expired(voucher):
    """SMS to the phone that bought a code when its time is up (once; switch off in Auto notifications)."""
    try:
        from apps.notifications.providers import send_sms
        from apps.notifications.services import render
        from apps.ops.extras import code_disabled, notify_settings, once

        if voucher.phone and notify_settings()["hotspot"] and not code_disabled("hotspot_expired") and once(f"hsexp:{voucher.pk}"):
            send_sms(voucher.phone, render("hotspot_expired", "sms", "en", {"code": voucher.code, "package": voucher.product.name})[1])
    except Exception:  # noqa: BLE001
        pass


def _router_for(voucher):
    if voucher.location_id and voucher.location.router_id:
        return voucher.location.router
    s = voucher.sessions.select_related("location__router").exclude(location__router=None).order_by("-started_at").first()
    return s.location.router if s else None


def expire_vouchers(skip=()):
    """Codes whose time is up, or that were never used before their sell-by date, are removed from the router or
    RADIUS even if NetPilot never saw a session for them (e.g. typed straight into the router's sign-in page).
    Without this, an unused or expired code could keep working directly on the router."""
    now = timezone.now()
    due = (Voucher.objects.filter(status__in=("active", "sold"), expires_at__lte=now)
           | Voucher.objects.filter(status__in=("sold", "available"), first_used_at__isnull=True, valid_until__lte=now))
    n = 0
    for v in due.exclude(pk__in=list(skip)).select_related("location__router").distinct()[:500]:
        router = _router_for(v) if v.provisioned else None
        if router:
            try:
                cut_off(v, router)
            except Exception as exc:  # noqa: BLE001 — retried next minute
                logger.warning("Hotspot %s: couldn't remove expired code on %s yet (%s)", v.code, router, exc)
                continue
        v.status = "expired"
        v.save(update_fields=["status"])
        n += 1
    return n


def hotspot_fup(voucher, pkg):
    """Hotspot FUP: after the profile's data in its period the code runs at the FUP plan's speed until the period
    starts afresh (daily at midnight; 7/30 days from the first sign-in)."""
    from decimal import Decimal

    from django.db.models import Sum

    from apps.ops.fup import UNIT_BYTES

    f = pkg.fup_profile
    if not f.is_active or f.service_type not in ("", "hotspot"):
        return None
    now = timezone.now()
    if f.period == "day":
        start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        n = {"7d": 7, "30d": 30}.get(f.period, 1)
        first = voucher.first_used_at or now
        start = first + timedelta(days=n * max(0, int((now - first).total_seconds() // (n * 86400))))
    agg = voucher.sessions.filter(started_at__gte=start).aggregate(i=Sum("bytes_in"), o=Sum("bytes_out"))
    used = int((agg["i"] or 0) + (agg["o"] or 0))
    over = used >= int(Decimal(f.limit_value) * UNIT_BYTES[f.unit])
    if over == voucher.fup_slowed:
        return None
    voucher.fup_slowed = over
    voucher.save(update_fields=["fup_slowed", "updated_at"])
    secs = int((voucher.expires_at - now).total_seconds()) if voucher.expires_at else None
    provision_voucher(voucher, voucher.location, seconds=secs)
    audit("hotspot.fup_slowed" if over else "hotspot.fup_lifted", target=voucher, metadata={"profile": f.name, "used": used})
    return over


def to_social_only(voucher):
    """A social bundle's data is used up: from now on the code opens only the chosen apps until its time ends."""
    from apps.network import mikrotik

    voucher.social_only = True
    voucher.save(update_fields=["social_only", "updated_at"])
    secs = int((voucher.expires_at - timezone.now()).total_seconds()) if voucher.expires_at else None
    loc = voucher.location
    provision_voucher(voucher, loc, seconds=secs)
    router = getattr(loc, "router", None)
    if router and router.provisioning_method != "radius":
        # Devices online now sign in again (automatically) under the apps-only profile.
        for s in voucher.sessions.filter(status="active").exclude(mac_address=""):
            try:
                mikrotik.call(router, "kick_hotspot_device", s.mac_address)
            except Exception:  # noqa: BLE001
                pass
    audit("hotspot.social_only", target=voucher, metadata={"apps": voucher.product.internet.social_apps})
    return voucher


def end_session(session, reason, actor=None):
    """Disconnect one device now (staff action, data bundle used up, voucher revoked)."""
    v, router = session.voucher, session.location.router
    if v and router:
        cut_off(v, router)
    now = timezone.now()
    session.status, session.ended_at, session.end_reason, session.ended_by = "terminated" if reason == "staff" else "expired", now, reason, actor
    session.save(update_fields=["status", "ended_at", "end_reason", "ended_by"])
    if v and reason == "data_cap":
        # The login is gone for every device, so every device's session ends and the code can't be used again.
        v.sessions.filter(status="active").update(status="expired", ended_at=now, end_reason="data_cap")
        v.status = "expired"
        v.save(update_fields=["status"])
    return session


def _uptime_seconds(text):
    """MikroTik uptime like "1w2d3h4m5s" → seconds."""
    import re

    units = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}
    return sum(int(n) * units[u] for n, u in re.findall(r"(\d+)([wdhms])", str(text or "")))


def start_clock(voucher, when):
    """The package time starts at the first sign-in, wherever that happened."""
    if voucher.first_used_at:
        return False
    voucher.first_used_at = when
    voucher.expires_at = when + timedelta(minutes=voucher.product.service_minutes)
    voucher.status = "active"
    voucher.save(update_fields=["first_used_at", "expires_at", "status"])
    return True


def discover_direct_logins():
    """Notice codes used straight on a venue router's sign-in page, not through the NetPilot page.

    For each one: start the package clock at the real first sign-in, create the session so time, data and devices
    are tracked, sign out devices beyond the package's device limit, and remove codes that are already used up."""
    from apps.network import mikrotik, radius
    from apps.network.models import Router

    from .models import HotspotLocation

    now = timezone.now()
    found = kicked = 0
    for router in Router.objects.filter(hotspotlocation__isnull=False).distinct():
        loc_default = HotspotLocation.objects.filter(router=router).first()
        if router.provisioning_method == "radius":
            codes = list(Voucher.objects.filter(provisioned=True, status__in=("sold", "active"), location__router=router)
                         .values_list("code", flat=True)[:2000])
            try:
                rows = radius.sign_ins(codes)
            except Exception as exc:  # noqa: BLE001
                logger.info("Hotspot sign-in check skipped for %s: %s", router, exc)
                continue
        else:
            try:
                rows = [{"user": r.get("user"), "mac": str(r.get("mac") or "").upper()[:17], "address": r.get("address") or "",
                         "start": now - timedelta(seconds=_uptime_seconds(r.get("uptime"))), "open": True,
                         "bytes_in": r.get("bytes_in", 0), "bytes_out": r.get("bytes_out", 0)}
                        for r in mikrotik.call(router, "active_hotspot") if r.get("user")]
            except Exception as exc:  # noqa: BLE001 — router offline; monitoring flags it
                logger.info("Hotspot sign-in check skipped for %s: %s", router, exc)
                continue
        by_code = {}
        for r in rows:
            by_code.setdefault(r["user"], []).append(r)
        for v in Voucher.objects.filter(code__in=list(by_code)).select_related("product__internet", "location"):
            vrows = by_code[v.code]
            loc = v.location or loc_default
            if v.location_id and v.location.router_id and v.location.router_id != router.id:
                # A code from another venue: not allowed here.
                for r in vrows:
                    if r.get("open") and r.get("mac"):
                        try:
                            mikrotik.call(router, "kick_hotspot_device", r["mac"])
                        except Exception:  # noqa: BLE001
                            pass
                continue
            if v.status in ("expired", "revoked") or (v.expires_at and v.expires_at <= now):
                try:
                    cut_off(v, router)
                except Exception:  # noqa: BLE001 — retried next run
                    pass
                continue
            if start_clock(v, min(r["start"] for r in vrows if r.get("start")) if any(r.get("start") for r in vrows) else now):
                found += 1
                audit("hotspot.direct_login", target=v, metadata={"router": router.pk, "code": v.code})
                if v.expires_at <= now:
                    continue  # expired already; expire_vouchers removes it within a minute
                if router.provisioning_method == "radius":
                    try:
                        provision_voucher(v, loc, seconds=int((v.expires_at - now).total_seconds()))
                    except Exception:  # noqa: BLE001
                        pass
            pkg = getattr(v.product, "internet", None)
            max_dev = (pkg.max_devices if pkg and pkg.max_devices else getattr(loc, "max_devices_per_voucher", 1)) or 1
            open_macs = []
            for r in vrows:
                if r.get("open") and r.get("mac") and r["mac"] not in open_macs:
                    open_macs.append(r["mac"])
            known = set(HotspotSession.objects.filter(voucher=v, status="active").values_list("mac_address", flat=True))
            known = {m.upper() for m in known if m}
            # Device-locked: every device that has used the code (and wasn't moved off it on purpose) holds a place
            # until the code ends — not just the devices online right now. Otherwise one code could be handed from
            # phone to phone, one after another, by typing it into the router's own sign-in page.
            allowed = set(known)
            for m in open_macs:
                if m in allowed:
                    continue
                if len(allowed) >= max_dev:
                    try:
                        mikrotik.call(router, "kick_hotspot_device", m)
                        kicked += 1
                        from .insights import note_extra_device

                        note_extra_device(v, mac=m, where=router.name, how="kick")
                    except Exception as exc:  # noqa: BLE001 — RADIUS Simultaneous-Use still refuses new sign-ins
                        logger.info("Hotspot %s: extra device %s not signed out (%s)", v.code, m, exc)
                    continue
                allowed.add(m)
                r = next(x for x in vrows if x.get("mac") == m)
                HotspotSession.objects.create(voucher=v, location=loc, phone=v.phone, mac_address=m,
                                              ip_address=r.get("address") or None, started_at=r.get("start") or now,
                                              expires_at=v.expires_at)
    return {"started": found, "kicked": kicked}


def sync_usage():
    """Every few minutes: copy each connected device's data use, IP and MAC from the venue router (or RADIUS
    accounting), and end sessions whose data bundle is used up. The router enforces the cap itself too."""
    from apps.network import mikrotik, radius

    for step in (discover_direct_logins, reconcile_vouchers, sync_failed_purchases):
        try:
            step()
        except Exception:  # noqa: BLE001 — one step never stops the others
            logger.exception("Hotspot %s failed", step.__name__)
    now = timezone.now()
    active = HotspotSession.objects.filter(status="active").select_related("voucher__product__internet", "location__router")
    by_router = {}
    for s in active:
        if s.location.router_id:
            by_router.setdefault(s.location.router, []).append(s)
    updated = ended = 0
    for router, sessions in by_router.items():
        live = {}
        if router.provisioning_method == "radius":
            for s in sessions:
                if s.voucher:
                    try:
                        u = radius.accounting_usage(s.voucher.code, s.started_at, s.mac_address or "")
                    except Exception:  # noqa: BLE001
                        u = None
                    if u:
                        live[s.voucher.code] = u
        else:
            try:
                for row in mikrotik.call(router, "active_hotspot"):
                    if row.get("user"):
                        live[row["user"]] = row
            except Exception as exc:  # noqa: BLE001 — monitoring marks the router offline; try again next run
                logger.info("Hotspot usage sync skipped for %s: %s", router, exc)
                continue
        for s in sessions:
            row = live.get(s.voucher.code) if s.voucher else None
            if row:
                s.bytes_in, s.bytes_out = int(row.get("bytes_in") or 0), int(row.get("bytes_out") or 0)
                if row.get("address"):
                    s.ip_address = row["address"]
                if row.get("mac") and not s.mac_address:
                    s.mac_address = row["mac"][:17]
                s.usage_synced_at = now
                s.save(update_fields=["bytes_in", "bytes_out", "ip_address", "mac_address", "usage_synced_at"])
                updated += 1
            pkg = getattr(s.voucher.product, "internet", None) if s.voucher else None
            cap = pkg.cap_bytes() if pkg else None
            if not HotspotSession.objects.filter(pk=s.pk, status="active").exists():
                continue  # ended above (e.g. the whole code ran out of data)
            if cap and bytes_used(s.voucher) < cap and router.provisioning_method == "radius" and row:
                # Keep RADIUS's data allowance equal to what's left, so signing out and back in never resets it.
                try:
                    secs = int((s.voucher.expires_at - now).total_seconds()) if s.voucher.expires_at else None
                    if secs is None or secs > 0:
                        provision_voucher(s.voucher, s.location, seconds=secs)
                except Exception:  # noqa: BLE001
                    pass
            if pkg and pkg.fup_profile_id:
                try:
                    hotspot_fup(s.voucher, pkg)
                except Exception as exc:  # noqa: BLE001
                    logger.info("Hotspot FUP check for %s skipped: %s", s.voucher.code, exc)
            if cap and bytes_used(s.voucher) >= cap and not s.voucher.social_only and pkg.social_apps \
                    and s.voucher.expires_at and s.voucher.expires_at > now:
                # Social media bundle: the data is finished but the time isn't — keep the chosen apps only.
                try:
                    to_social_only(s.voucher)
                except Exception as exc:  # noqa: BLE001 — router unreachable: tried again on the next sync
                    logger.warning("Hotspot %s: couldn't switch to social apps yet (%s)", s.voucher.code, exc)
                continue
            if cap and bytes_used(s.voucher) >= cap and not s.voucher.social_only:
                try:
                    end_session(s, "data_cap")
                    ended += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Hotspot %s: data bundle used up but couldn't disconnect yet (%s)", s.voucher.code, exc)
    return {"updated": updated, "ended": ended}
