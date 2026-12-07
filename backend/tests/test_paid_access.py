"""No internet without payment: the 5-minute paid-access guard."""
import os

import pytest

from apps.core.operations import audit_paid_access
from apps.core.models import SecurityAlert
from apps.network import radius
from apps.subscriptions.models import Subscription, SubscriptionEvent

pytestmark = pytest.mark.django_db


@pytest.fixture
def no_radius(settings, monkeypatch):
    settings.RADIUS = {**settings.RADIUS, "DATABASE_URL": ""}
    monkeypatch.setattr("apps.subscriptions.services._network", lambda sub, action: None)


def _real_running_plan():
    sub = Subscription.objects.filter(status="active", package__category="internet").select_related("customer__user").first()
    Subscription.objects.filter(pk=sub.pk).update(is_demo=False)
    sub.customer.user.is_demo = False
    sub.customer.user.save(update_fields=["is_demo"])
    SubscriptionEvent.objects.filter(subscription=sub).delete()
    sub.payments.update(status="failed")
    return Subscription.objects.get(pk=sub.pk)


def test_running_plan_with_no_payment_behind_it_is_stopped_and_flagged(seeded, no_radius):
    sub = _real_running_plan()
    assert audit_paid_access()["unpaid_stopped"] == 1
    sub.refresh_from_db()
    assert sub.status == "suspended" and "No payment" in sub.suspended_reason
    assert SecurityAlert.objects.filter(code=f"money.unpaid_access.{sub.pk}").exists()


@pytest.mark.parametrize("how", ["payment", "staff", "credit"])
def test_paid_or_authorised_plans_keep_running(seeded, no_radius, how):
    from apps.accounts.models import User

    sub = _real_running_plan()
    if how == "payment":
        SubscriptionEvent.objects.create(subscription=sub, event="extended", detail={"payment": "42"})
    elif how == "staff":
        SubscriptionEvent.objects.create(subscription=sub, event="activated", detail={"payment": ""},
                                         actor=User.objects.filter(role="isp_owner").first())
    else:
        SubscriptionEvent.objects.create(subscription=sub, event="auto_renewed_from_credit", detail={})
    assert audit_paid_access()["unpaid_stopped"] == 0
    sub.refresh_from_db()
    assert sub.status == "active"


def test_demo_plans_are_left_alone(seeded, no_radius):
    assert audit_paid_access()["unpaid_stopped"] == 0


needs_radius = pytest.mark.skipif(not os.environ.get("NETPILOT_RADIUS_TEST"), reason="needs the test RADIUS database")


@needs_radius
def test_logins_added_by_hand_or_switched_back_on_outside_netpilot_are_blocked(seeded, no_radius, settings):
    import psycopg

    from apps.hotspot.models import Voucher
    from apps.network.models import PPPoEAccount

    settings.RADIUS = {**settings.RADIUS, "MODE": "live",
                       "DATABASE_URL": os.environ.get("RADIUS_TEST_DB", "postgres://np:np@localhost:5432/radius")}
    from apps.core.models import IntegrationConfig

    IntegrationConfig.objects.filter(kind="freeradius").update(mode="live")
    with psycopg.connect(settings.RADIUS["DATABASE_URL"]) as conn, conn.cursor() as cur:
        for t in ("radcheck", "radreply", "radusergroup"):
            cur.execute(f"DELETE FROM {t}")  # noqa: S608
        conn.commit()
    # someone typed a free login straight into RADIUS
    radius._write_sql("freeloader", "pw", "default", {}, True)
    # a suspended customer's login was switched back on by hand
    acct = PPPoEAccount.objects.select_related("subscription").first()
    Subscription.objects.filter(pk=acct.subscription_id).update(status="suspended")
    radius._write_sql(acct.username, "pw", "default", {}, True)
    # a used-up Wi-Fi code still allowed
    from apps.catalog.models import Product

    v = Voucher.objects.create(code="USEDUP01", password="x", product=Product.objects.filter(category="hotspot").first(),
                               status="expired")
    radius._write_sql(v.code, "pw", "default", {}, True)
    # a paying customer's login must stay on
    good = PPPoEAccount.objects.exclude(pk=acct.pk).filter(subscription__status="active").first()
    radius._write_sql(good.username, "pw", "default", {}, True)

    out = audit_paid_access()
    assert out["unknown_blocked"] == 1 and out["reenabled_blocked"] == 1 and out["dead_codes_blocked"] == 1
    state = radius.logins()
    assert state["freeloader"] is False and state[acct.username] is False and state[v.code] is False
    assert state[good.username] is True
    assert SecurityAlert.objects.filter(code="ops.unknown_radius_login").exists()
