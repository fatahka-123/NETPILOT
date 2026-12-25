import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

PW = "TestPass!2026x"


@pytest.fixture
def seeded(db, settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    import os

    os.environ["NETPILOT_DEMO_PASSWORD"] = PW
    call_command("seed_demo", verbosity=0)
    return True


@pytest.fixture
def roles(db):
    call_command("seed_demo", "--minimal", verbosity=0)


def login(email, password=PW):
    c = APIClient()
    r = c.post("/api/v1/accounts/login/", {"email": email, "password": password}, format="json")
    assert r.status_code == 200, r.content
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
    return c


@pytest.fixture
def as_user():
    return lambda local: login(f"{local}@demo.netpilot.co.ke")


def stk_callback(pay, code=0, amount=None, receipt="QAB1C2D3E4"):
    body = {"MerchantRequestID": pay.merchant_request_id, "CheckoutRequestID": pay.checkout_request_id, "ResultCode": code,
            "ResultDesc": "ok" if code == 0 else "Request cancelled by user"}
    if code == 0:
        body["CallbackMetadata"] = {"Item": [{"Name": "Amount", "Value": float(amount if amount is not None else pay.amount)},
                                             {"Name": "MpesaReceiptNumber", "Value": receipt}, {"Name": "PhoneNumber", "Value": 254722000001}]}
    return {"Body": {"stkCallback": body}}


@pytest.fixture(autouse=True)
def run_on_commit_immediately(monkeypatch):
    """Tests run inside a transaction; execute on_commit hooks (fulfilment, provisioning) immediately as production would."""
    from django.db import transaction

    monkeypatch.setattr(transaction, "on_commit", lambda func, using=None, robust=False: func())


@pytest.fixture(autouse=True)
def clear_cache():
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()



def guest_token(phone):
    """A Wi-Fi guest who has already confirmed their phone with the SMS code (needed before paying)."""
    import secrets

    from django.utils import timezone

    from apps.accounts.validators import normalize_ke_phone
    from apps.hotspot.models import HotspotGuest

    tok = secrets.token_urlsafe(24)
    HotspotGuest.objects.create(phone=normalize_ke_phone(phone), token=tok, verified_at=timezone.now(),
                                accepted_terms_at=timezone.now())
    return tok


@pytest.fixture(autouse=True)
def send_notifications_inline(settings):
    """Production sends SMS/email in the background; tests send inline so results can be checked straight away."""
    settings.NETPILOT_ASYNC_DELIVERY = False


def prove_job(wo_id, code="123456"):
    """Give a work order a photo and a known customer code, as the technician's visit would (see apps/support/desk.py)."""
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.utils import timezone

    from apps.support import desk
    from apps.support.models import WorkOrder, WorkOrderPhoto

    wo = WorkOrder.objects.get(pk=wo_id)
    WorkOrderPhoto.objects.create(work_order=wo, image=SimpleUploadedFile("job.jpg", b"x", content_type="image/jpeg"))
    WorkOrder.objects.filter(pk=wo.pk).update(confirm_code_hash=desk._code_hash(wo, code), confirm_code_sent_at=timezone.now())
    return code
