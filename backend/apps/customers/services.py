from django.db import transaction
from django.utils import timezone

from .models import Customer


def next_account_number():
    year = timezone.now().strftime("%y")
    last = Customer.objects.filter(account_number__startswith=f"NP{year}").order_by("-account_number").first()
    seq = int(last.account_number[4:]) + 1 if last else 1
    return f"NP{year}{seq:06d}"


@transaction.atomic
def create_customer_for_user(user, customer_type="residential", **extra):
    customer = Customer.objects.create(user=user, account_number=next_account_number(), customer_type=customer_type,
                                       verification_status="not_required" if customer_type == "hotspot" else "unverified",
                                       **extra)
    from apps.rewards.services import ensure_referral_code

    ensure_referral_code(customer)
    return customer
