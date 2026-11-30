from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.audit import audit

from .models import HotspotPurchase, HotspotSession, Voucher, VoucherBatch


def _limit_uptime(minutes):
    d, rem = divmod(minutes, 1440)
    h, m = divmod(rem, 60)
    return f"{d}d{h:02d}:{m:02d}:00" if d else f"{h:02d}:{m:02d}:00"


def provision_voucher(voucher, location):
    """Create the hotspot user on the location's router (or RADIUS) — username=code."""
    from apps.network import mikrotik, radius

    pkg = getattr(voucher.product, "internet", None)
    if not pkg or not location or not location.router:
        return {"skipped": "no router/profile"}
    router = location.router
    minutes = voucher.product.service_minutes
    shared = pkg.max_devices or location.max_devices_per_voucher
    if router.provisioning_method == "radius":
        radius.upsert_user(voucher.code, voucher.password, pkg.profile_name, pkg.rate_limit(), service="hotspot",
                           session_timeout=minutes * 60)
        result = {"radius": True}
    else:
        mikrotik.call(router, "ensure_hotspot_profile", pkg.profile_name, pkg.rate_limit(), shared)
        result = mikrotik.call(router, "upsert_hotspot_user", voucher.code, voucher.password, pkg.profile_name,
                               _limit_uptime(minutes), f"NetPilot voucher {voucher.code}")
    voucher.provisioned = True
    voucher.save(update_fields=["provisioned"])
    return result


@transaction.atomic
def generate_batch(product, quantity, created_by, location=None, valid_days=90, name=""):
    if product.category != "hotspot":
        raise ValidationError("Vouchers can only be generated for hotspot products.")
    if not 1 <= quantity <= 5000:
        raise ValidationError("Quantity must be 1–5000.")
    batch = VoucherBatch.objects.create(name=name or f"{product.name} ×{quantity}", product=product, location=location,
                                        quantity=quantity, created_by=created_by,
                                        valid_until=timezone.now() + timedelta(days=valid_days))
    codes = set()
    while len(codes) < quantity:
        c = Voucher.new_code()
        if c not in codes and not Voucher.objects.filter(code=c).exists():
            codes.add(c)
    Voucher.objects.bulk_create([Voucher(code=c, password=Voucher.new_code()[:6], product=product, batch=batch, location=location,
                                         valid_until=batch.valid_until) for c in codes])
    audit("hotspot.voucher_batch", target=batch, actor=created_by, metadata={"quantity": quantity})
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
    try:
        provision_voucher(v, purchase.location)
    except Exception as exc:  # noqa: BLE001 — voucher still valid; provisioning retried at login
        audit("hotspot.provision_failed", target=v, metadata={"error": str(exc)})
    from apps.notifications.providers import send_sms

    try:
        mins = purchase.product.service_minutes
        send_sms(purchase.phone, f"NetPilot Wi-Fi voucher: {v.code} (password {v.password}). Valid {mins // 60}h{mins % 60:02d}m once activated.")
    except Exception:  # noqa: BLE001
        pass
    if purchase.location.partner_id:
        from apps.partners.services import record_hotspot_commission

        record_hotspot_commission(purchase, payment)
    return v


@transaction.atomic
def voucher_login(code, location, mac="", ip=None, phone=""):
    v = Voucher.objects.select_for_update().filter(code=code.strip().upper()).first()
    now = timezone.now()
    if not v or v.status in ("revoked", "expired"):
        raise ValidationError({"code": "Invalid or expired voucher."})
    if v.location_id and v.location_id != location.id:
        raise ValidationError({"code": "This voucher is for a different location."})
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
    active = HotspotSession.objects.filter(voucher=v, status="active").exclude(mac_address=mac)
    if active.count() >= max_dev:
        raise ValidationError({"code": f"Device limit reached ({max_dev})."})
    if not v.first_used_at:
        v.first_used_at = now
        v.expires_at = now + timedelta(minutes=v.product.service_minutes)
    v.status = "active"
    v.save()
    if not v.provisioned:
        provision_voucher(v, location)
    session, _ = HotspotSession.objects.update_or_create(
        voucher=v, mac_address=mac, status="active",
        defaults={"location": location, "phone": phone or v.phone, "ip_address": ip, "started_at": now, "expires_at": v.expires_at})
    return {"username": v.code, "password": v.password, "expires_at": v.expires_at, "session_id": session.id,
            "login_url": location.login_url, "remaining_seconds": int((v.expires_at - now).total_seconds())}


def expire_sessions():
    now = timezone.now()
    n = 0
    for s in HotspotSession.objects.filter(status="active", expires_at__lte=now).select_related("voucher", "location__router"):
        s.status, s.ended_at = "expired", now
        s.save(update_fields=["status", "ended_at"])
        n += 1
        v = s.voucher
        if v and v.expires_at and v.expires_at <= now and v.status != "expired":
            v.status = "expired"
            v.save(update_fields=["status"])
            try:
                if s.location.router:
                    from apps.network import mikrotik

                    mikrotik.call(s.location.router, "remove_hotspot_user", v.code)
            except Exception:  # noqa: BLE001
                pass
    return n
