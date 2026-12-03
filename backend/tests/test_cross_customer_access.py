"""One customer can never read or change another customer's records by guessing an ID."""
import pytest

from apps.accounts.models import User

from .conftest import login

pytestmark = pytest.mark.django_db
A = "/api/v1"


def _ids(model_path, **filters):
    from django.apps import apps

    app, name = model_path.split(".")
    return list(apps.get_model(app, name).objects.filter(**filters).values_list("pk", flat=True)[:3])


ENDPOINTS = [
    ("payments.Payment", "customer__user", "/payments/payments/{}/"),
    ("payments.Invoice", "customer__user", "/payments/invoices/{}/"),
    ("subscriptions.Subscription", "customer__user", "/subscriptions/subscriptions/{}/"),
    ("support.Ticket", "customer__user", "/support/tickets/{}/"),
    ("customers.Customer", "user", "/customers/customers/{}/"),
    ("smartliving.Property", "owner", "/smartliving/properties/{}/"),
]


@pytest.mark.parametrize("model,owner_path,url", ENDPOINTS)
def test_customer_cannot_open_someone_elses_record(seeded, model, owner_path, url):
    jane = User.objects.get(email="customer@demo.netpilot.co.ke")
    john = login("john@demo.netpilot.co.ke")
    ids = _ids(model, **{owner_path: jane})
    if not ids:
        pytest.skip(f"no {model} for the other customer in demo data")
    for pk in ids:
        r = john.get(A + url.format(pk))
        assert r.status_code in (403, 404), f"{url.format(pk)} → {r.status_code}"
        r = john.patch(A + url.format(pk), {"notes": "x"}, format="json")
        assert r.status_code in (403, 404, 405), f"PATCH {url.format(pk)} → {r.status_code}"


def test_customer_lists_only_show_their_own(seeded):
    john = login("john@demo.netpilot.co.ke")
    me = User.objects.get(email="john@demo.netpilot.co.ke")
    from apps.payments.models import Payment

    rows = john.get(A + "/payments/payments/?page_size=200").json()
    rows = rows["results"] if isinstance(rows, dict) else rows
    mine = set(Payment.objects.filter(customer__user=me).values_list("pk", flat=True))
    assert {r["id"] for r in rows} <= mine
