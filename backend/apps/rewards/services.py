"""Loyalty & referrals. All rewards are ledger entries with idempotency keys — they cannot be duplicated."""
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.audit import audit

from .models import Campaign, PointsTransaction, Redemption, Referral, ReferralCode, RewardItem, RewardRule


def ensure_referral_code(customer):
    obj = ReferralCode.objects.filter(customer=customer).first()
    if obj:
        return obj
    for _ in range(10):
        try:
            with transaction.atomic():
                return ReferralCode.objects.create(customer=customer, code=ReferralCode.generate())
        except IntegrityError:
            continue
    raise RuntimeError("Could not allocate referral code")


def points_balance(customer):
    now = timezone.now()
    return PointsTransaction.objects.filter(customer=customer, status="posted").filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now) | Q(points__lt=0)).aggregate(s=Sum("points"))["s"] or 0


def campaign_rewards_used(c):
    """Rewards given under a campaign: from its own rules, plus referrals made during it."""
    return (PointsTransaction.objects.filter(rule__campaign=c).exclude(status="rejected").count()
            + Referral.objects.filter(campaign=c, status="rewarded").count())


def campaign_open(c, now=None):
    """Running now and not past its 'Max rewards total'."""
    now = now or timezone.now()
    if not (c.is_active and c.starts_at <= now <= c.ends_at):
        return False
    return not (c.max_rewards_total and campaign_rewards_used(c) >= c.max_rewards_total)


def _active_campaign_multiplier():
    now = timezone.now()
    for c in Campaign.objects.filter(is_active=True, starts_at__lte=now, ends_at__gte=now).order_by("-multiplier"):
        if campaign_open(c, now):
            return c.multiplier, c
    return Decimal(1), None


def _post(customer, points, reason, key, rule=None):
    status = "pending_approval" if rule and rule.requires_approval else "posted"
    exp = timezone.now() + timedelta(days=rule.expires_after_days) if rule and rule.expires_after_days else None
    try:
        with transaction.atomic():
            return PointsTransaction.objects.create(customer=customer, points=int(points), reason=reason[:255], rule=rule,
                                                    status=status, expires_at=exp, idempotency_key=key[:80])
    except IntegrityError:
        return None  # already awarded


def _apply_rule(rule, customer, key, reason, amount=None, multiplier=Decimal(1)):
    if rule.campaign_id and not campaign_open(rule.campaign):
        return None  # a campaign's own reward only runs during the campaign and up to its limit
    if rule.max_per_customer_per_month:
        month = timezone.now() - timedelta(days=30)
        if PointsTransaction.objects.filter(customer=customer, rule=rule, created_at__gte=month).count() >= rule.max_per_customer_per_month:
            return None
    if rule.reward_type == "points":
        pts = rule.value
        if rule.points_per_100_kes and amount:
            pts = Decimal(amount) / 100 * rule.points_per_100_kes
        return _post(customer, pts * multiplier, reason, key, rule)
    if rule.reward_type == "credit":
        from apps.payments.wallet import add_credit

        exp = timezone.now() + timedelta(days=rule.expires_after_days) if rule.expires_after_days else None
        return add_credit(customer, rule.value * multiplier, "loyalty" if rule.event != "referral_qualified" else "referral",
                          reason, expires_at=exp, idempotency_key=key)
    if rule.reward_type == "days":
        sub = customer.subscriptions.filter(status__in=["active", "grace"]).first()
        if sub and not PointsTransaction.objects.filter(idempotency_key=key).exists():
            Subscription = type(sub)
            Subscription.objects.filter(pk=sub.pk).update(expires_at=sub.expires_at + timedelta(days=int(rule.value)))
            _post(customer, 0, f"{reason} (+{int(rule.value)} days)", key, rule)
        return sub


def fraud_checks(referrer, referred):
    flags = []
    ru, nu = referrer.user, referred.user
    if ru.phone and ru.phone == nu.phone:
        flags.append("same_phone")
    if ru.email.split("@")[-1] == nu.email.split("@")[-1] and ru.email.split("@")[0][:5] == nu.email.split("@")[0][:5]:
        flags.append("similar_email")
    rl, nl = referrer.primary_location, referred.primary_location
    if rl and nl and rl.address_line.strip().lower() == nl.address_line.strip().lower():
        flags.append("same_address")
    recent = Referral.objects.filter(referrer=referrer, created_at__gte=timezone.now() - timedelta(days=1)).count()
    if recent >= 5:
        flags.append("high_velocity")
    from apps.accounts.models import LoginEvent

    r_ips = set(LoginEvent.objects.filter(user=ru).exclude(ip_address=None).values_list("ip_address", flat=True)[:50])
    n_ips = set(LoginEvent.objects.filter(user=nu).exclude(ip_address=None).values_list("ip_address", flat=True)[:50])
    if r_ips & n_ips:
        flags.append("shared_ip")
    return flags


def record_referral_signup(code, new_customer):
    rc = ReferralCode.objects.filter(code__iexact=code.strip()).select_related("customer").first()
    if not rc or rc.customer_id == new_customer.id or hasattr(new_customer, "referred_by"):
        return None
    _, campaign = _active_campaign_multiplier()
    ref = Referral.objects.create(referrer=rc.customer, referred=new_customer, code=rc.code, campaign=campaign)
    flags = fraud_checks(rc.customer, new_customer)
    if flags:
        ref.fraud_flags = flags
        ref.save(update_fields=["fraud_flags"])
    return ref


def award_for_renewal(customer, payment):
    if getattr(payment, "method", "") == "wallet":
        # Paid with NetPilot credit: no new points and no referral reward — otherwise credit could buy points that buy
        # credit, or a referral could "qualify" without anyone paying real money. (Demo payments can't happen live.)
        return
    mult, _ = _active_campaign_multiplier()
    for rule in RewardRule.objects.filter(event="renewal", is_active=True, min_amount__lte=payment.amount):
        _apply_rule(rule, customer, f"renewal:{payment.pk}:{rule.pk}", f"Renewal {payment.reference}", payment.amount, mult)
    # Referral qualifies on the referred customer's first completed payment.
    ref = Referral.objects.filter(referred=customer, status="signed_up").select_related("referrer").first()
    if ref:
        ref.qualified_at = timezone.now()
        if ref.fraud_flags and any(f in ref.fraud_flags for f in ("same_phone", "same_address", "shared_ip")):
            ref.status = "rejected"
            ref.save()
            audit("rewards.referral_rejected", target=ref, metadata={"flags": ref.fraud_flags})
            return
        ref.status = "qualified"
        ref.save()
        for rule in RewardRule.objects.filter(event="referral_qualified", is_active=True):
            _apply_rule(rule, ref.referrer, f"referral:{ref.pk}:{rule.pk}", f"Referral: {customer.display_name} joined", multiplier=mult)
        for rule in RewardRule.objects.filter(event="referral_welcome", is_active=True):
            _apply_rule(rule, customer, f"welcome:{ref.pk}:{rule.pk}", "Welcome reward (referred by a friend)", multiplier=mult)
        ref.status, ref.rewarded_at = "rewarded", timezone.now()
        ref.save()
        from apps.notifications.services import notify

        notify(ref.referrer.user, "referral_reward", {"reward": "a referral reward", "friend": customer.user.first_name or "a friend"})


@transaction.atomic
def redeem(customer, item: RewardItem):
    from apps.customers.models import Customer

    # One redemption at a time per customer (two taps at once can't both spend the same points), and the item's
    # stock is locked too.
    Customer.objects.select_for_update().filter(pk=customer.pk).first()
    item = RewardItem.objects.select_for_update().get(pk=item.pk)
    if not item.is_active:
        raise ValidationError("This reward is not available.")
    if item.stock is not None and item.stock <= 0:
        raise ValidationError("Out of stock.")
    bal = points_balance(customer)
    if bal < item.points_cost:
        raise ValidationError(f"You need {item.points_cost} points (you have {bal}).")
    key = f"redeem:{customer.pk}:{item.pk}:{secrets.token_hex(6)}"
    PointsTransaction.objects.create(customer=customer, points=-item.points_cost, reason=f"Redeemed: {item.name}", idempotency_key=key)
    details, code = {}, ""
    if item.reward_type == "credit":
        from apps.payments.wallet import add_credit

        add_credit(customer, item.value, "loyalty", f"Reward: {item.name}", idempotency_key=f"{key}:credit",
                   expires_at=timezone.now() + timedelta(days=90))
    elif item.reward_type == "days":
        sub = customer.subscriptions.filter(status__in=["active", "grace"]).first()
        if not sub:
            raise ValidationError("You need an active subscription to redeem free days.")
        type(sub).objects.filter(pk=sub.pk).update(expires_at=sub.expires_at + timedelta(days=int(item.value)))
        details["days_added"] = int(item.value)
    elif item.reward_type in ("discount", "marketplace", "partner_offer", "upgrade"):
        from apps.catalog.models import Promotion

        code = "RW" + secrets.token_hex(3).upper()
        promo = Promotion.objects.create(code=code, name=f"Reward: {item.name}",
                                         discount_type="percent" if item.reward_type != "upgrade" else "free_upgrade",
                                         value=item.value, upgrade_to=item.upgrade_product, starts_at=timezone.now(),
                                         ends_at=timezone.now() + timedelta(days=60), max_redemptions=1)
        details["promo_code"] = promo.code
    if item.stock is not None:
        item.stock -= 1
        item.save(update_fields=["stock"])
    r = Redemption.objects.create(customer=customer, item=item, points_spent=item.points_cost, voucher_code=code, details=details)
    audit("rewards.redeemed", target=r, actor=customer.user)
    return r


def retention_used_recently(customer, days=180):
    """Free days to stay were given to this customer in the last 6 months (counted from what was actually given, so
    withdrawing or re-opening a request can't hide it)."""
    from apps.subscriptions.models import CancellationRequest

    since = timezone.now() - timedelta(days=days)
    return (PointsTransaction.objects.filter(customer=customer, idempotency_key__startswith="retention:", created_at__gte=since).exists()
            or CancellationRequest.objects.filter(subscription__customer=customer, status="retained", updated_at__gte=since).exists())


def retention_offer_for(subscription):
    """Retention offers use account/service data only (no demographic profiling).

    At most one accepted offer per customer every 6 months, so "ask to cancel, take free days, repeat" doesn't work."""
    if retention_used_recently(subscription.customer):
        return ""
    if not retention_eligible(subscription):
        return ""
    months = (timezone.now() - subscription.customer.created_at).days // 30
    if months >= 6:
        return "Loyal customer offer: 7 free days added to your plan if you stay."
    if subscription.customer.tickets.filter(status__in=["open", "assigned", "in_progress"]).exists():
        return "Let us fix your open support issue first — plus 3 free days."
    return "Stay with us: 3 free days added to your plan."


def retention_eligible(subscription):
    """Free days to stay are only for real, paying customers: plan running now, a customer for 30+ days, and at least
    two real payments (M-Pesa, cash or bank — not credit). Stops "sign up, pay once, ask to cancel, take free days"."""
    from apps.payments.models import Payment

    now = timezone.now()
    if subscription.status != "active" or not subscription.expires_at or subscription.expires_at <= now:
        return False
    if (now - subscription.customer.created_at).days < 30:
        return False
    real = Payment.objects.filter(customer=subscription.customer, status="completed", is_demo=False).exclude(method="wallet").count()
    return real >= 2


def retention_minutes(cancel_request):
    """3 or 7 days, but never more than one period of the customer's own plan (a daily plan gets 1 day, hourly 1 hour)."""
    sub = cancel_request.subscription
    days = 7 if "7 free days" in cancel_request.retention_offer else 3
    return min(days * 1440, sub.package.service_minutes or 1440)


def apply_retention_offer(cancel_request):
    sub = cancel_request.subscription
    if not retention_eligible(sub):
        from rest_framework.exceptions import ValidationError

        raise ValidationError("This offer is no longer available for this plan.")
    minutes = retention_minutes(cancel_request)
    days = round(minutes / 1440, 2)
    key = f"retention:{cancel_request.pk}"
    if PointsTransaction.objects.filter(idempotency_key=key).exists():
        return
    if sub.expires_at:
        type(sub).objects.filter(pk=sub.pk).update(expires_at=sub.expires_at + timedelta(minutes=minutes))
        try:
            from apps.network.provisioning import refresh_paid_time

            sub.refresh_from_db()
            refresh_paid_time(sub)
        except Exception:  # noqa: BLE001 — the 2-minute network check catches up
            pass
    PointsTransaction.objects.create(customer=sub.customer, points=0, reason=f"Retention offer: +{days} days", idempotency_key=key)
    audit("rewards.retention_offer_applied", target=sub, metadata={"days": days})


def reverse_rewards_for_payment(payment):
    """A payment was fully refunded: take back the points and credit it earned (idempotent)."""
    from apps.payments.models import WalletTransaction
    from apps.payments.wallet import spend_credit, wallet_balance

    customer = payment.customer
    if customer is None:
        return 0
    prefix = f"renewal:{payment.pk}:"
    n = 0
    for t in PointsTransaction.objects.filter(customer=customer, idempotency_key__startswith=prefix, points__gt=0):
        if _post(customer, -t.points, f"Reversed: refund of {payment.reference}", f"rev:{t.idempotency_key}"[:80]):
            n += 1
    for w in WalletTransaction.objects.filter(customer=customer, idempotency_key__startswith=prefix, amount__gt=0):
        ref = f"rev:{w.idempotency_key}"[:64]
        if WalletTransaction.objects.filter(customer=customer, reference=ref).exists():
            continue
        take = min(Decimal(w.remaining if w.remaining is not None else w.amount), wallet_balance(customer))
        if take > 0:
            spend_credit(customer, take, f"Reversed reward: refund of {payment.reference}", reference=ref)
            n += 1
    if n:
        audit("rewards.reversed_after_refund", target=payment, metadata={"items": n})
    return n
