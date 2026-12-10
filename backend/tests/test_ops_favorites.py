"""Second batch ("Favorites"): automatic messages, renew links, SMS cleaning, voucher bulk/print, CSV import,
self-install, expired check, leads, clean-up, AP IPs, device-pass correction, users directory."""
import io
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.hotspot.models import Voucher
from apps.network.models import Router
from apps.ops import extras
from apps.subscriptions.models import Subscription

from .conftest import login
from .test_hotspot_reuse import _sold, _venue

pytestmark = pytest.mark.django_db
O = "/api/v1/ops"


def test_auto_notifications_edit_switch_off_and_policy(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    d = owner.get(f"{O}/auto-notifications/").json()
    assert {m["code"] for m in d["messages"]} >= {"subscription_expired", "renewal_reminder", "unpaid_reminder", "hotspot_access"}
    r = owner.post(f"{O}/auto-notifications/", {"messages": [{"code": "subscription_expired", "text": "Hi [[name]], [[package]] ended."},
                                                             {"code": "registration", "enabled": False}],
                                                "reminder_days": [7, 3, 1], "unpaid_days": 5, "channel": "sms"}, format="json").json()
    msg = next(m for m in r["messages"] if m["code"] == "subscription_expired")
    assert msg["text"] == "Hi {name}, {package} ended."
    assert not next(m for m in r["messages"] if m["code"] == "registration")["enabled"]
    assert r["settings"]["reminder_days"] == [7, 3, 1] and r["settings"]["unpaid_days"] == 5
    assert extras.apply_channel_policy(["in_app", "sms", "whatsapp"]) == ["in_app", "sms"]
    assert login("support@demo.netpilot.co.ke").get(f"{O}/auto-notifications/").status_code == 403


def test_sms_text_is_cleaned():
    assert extras.sms_clean("Café™ “deal” — 50% off 🎉") == 'CafeTM "deal" - 50% off'


def test_renew_link_pays_without_login(seeded):
    sub = Subscription.objects.filter(status="active", package__category="internet").first()
    token = extras.renew_token(sub)
    c = APIClient()
    info = c.get(f"{O}/renew/{token}/").json()
    assert info["plan"] == sub.package.name and "account" in info
    r = c.post(f"{O}/renew/{token}/", {"phone": "0712000999"}, format="json")
    assert r.status_code == 201
    assert c.get(f"{O}/renew/{token}/payments/{r.json()['payment_id']}/").status_code == 200
    assert c.get(f"{O}/renew/bad-token/").status_code == 400


def test_voucher_bulk_export_and_delete_only_unused(seeded):
    loc = _venue()
    owner = login("owner@demo.netpilot.co.ke")
    unused, used = _sold(loc), _sold(loc)
    Voucher.objects.filter(pk=used.pk).update(first_used_at=timezone.now(), status="active", expires_at=timezone.now() + timedelta(hours=1))
    csv_text = owner.post(f"{O}/voucher-bulk/", {"ids": [unused.id, used.id], "action": "export"}, format="json").content.decode()
    assert unused.code in csv_text and used.code in csv_text
    assert owner.post(f"{O}/voucher-bulk/", {"ids": [unused.id, used.id], "action": "delete"}, format="json").json()["deleted"] == 1
    assert Voucher.objects.filter(pk=used.pk).exists() and not Voucher.objects.filter(pk=unused.pk).exists()


def test_print_vouchers_and_mark_printed(seeded):
    loc = _venue()
    owner = login("owner@demo.netpilot.co.ke")
    pkg = loc.packages.order_by("price").first()
    b = owner.post("/api/v1/hotspot/voucher-batches/", {"product": pkg.id, "quantity": 4, "location": loc.id}, format="json").json()
    rows = owner.get(f"{O}/print-vouchers/?batch={b['id']}&limit=3").json()["rows"]
    assert len(rows) == 3 and rows[0]["released"]
    owner.post(f"{O}/print-vouchers/", {"batches": [b["id"]]}, format="json")
    assert owner.get(f"{O}/print-vouchers/?hide_printed=1&batch={b['id']}").json()["rows"] == []


def test_csv_import_preview_then_commit_and_paid_only_for_owner(seeded):
    owner, ops = login("owner@demo.netpilot.co.ke"), login("ops@demo.netpilot.co.ke")
    r = Router.objects.first()
    data = ("username,name,number,password,plan,speed,price,validity,expiry\n"
            "csvuser1,Jane Doe,0711000123,pw123456,Import Home 7,7M/3M,1500,1 Months,2030-01-31\n"
            "csvuser2,John Doe,0711000124,,Import Home 7,,,,\n")

    def up(client, commit):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return client.post(f"{O}/import-csv/", {"file": SimpleUploadedFile("people.csv", data.encode(), content_type="text/csv"), "router": r.id, "service_type": "pppoe",
                                                "default_password": "default1", "commit": "true" if commit else "false"}, format="multipart")
    prev = up(ops, False).json()
    assert len(prev["rows"]) == 2 and prev["note"]
    assert Subscription.objects.filter(pppoe__username="csvuser1").count() == 0  # nothing saved on preview
    res = up(ops, True).json()
    assert res["created"] == 2
    assert Subscription.objects.get(pppoe__username="csvuser1").status == "awaiting_payment"  # not owner: no paid time
    Subscription.objects.filter(pppoe__username__in=["csvuser1", "csvuser2"]).delete()
    from apps.network.models import PPPoEAccount

    PPPoEAccount.objects.filter(username__in=["csvuser1", "csvuser2"]).delete()
    up(owner, True)
    assert Subscription.objects.get(pppoe__username="csvuser1").status == "active"


def test_self_install_command_and_script(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post(f"{O}/self-install/", {"name": "New site"}, format="json").json()
    assert "/tool fetch" in r["command"] and "/import netpilot.rsc" in r["command"]
    token = r["command"].split("/install/")[1].split("/")[0]
    script = APIClient().get(f"{O}/install/{token}/").content.decode()
    assert "/system identity" in script and "<CHOOSE-A-STRONG-PASSWORD>" not in script
    assert APIClient().get(f"{O}/install/bad/").status_code == 403


def test_expired_check_finds_and_fixes(seeded):
    from apps.network import mikrotik

    owner = login("owner@demo.netpilot.co.ke")
    r = Router.objects.filter(management="direct").first()
    mikrotik.call(r, "upsert_ppp_secret", "stranger1", "x", "default")
    st = mikrotik.client_for(r)._state()
    st.setdefault("ppp_active", []).append({"name": "stranger1", "address": "10.10.0.99"})
    mikrotik.client_for(r)._save(st)
    chk = owner.get(f"{O}/router-expired/{r.id}/").json()
    assert any(p["problem"].startswith("Online with a login") for p in chk["problems"]) and "np-expired" in chk["script"]


def test_leads_convert_and_cleanup_owner_only(seeded):
    from apps.coverage.models import Lead

    owner, ops = login("owner@demo.netpilot.co.ke"), login("ops@demo.netpilot.co.ke")
    lead = Lead.objects.create(name="Mary Wanjiku", phone="0711333444", address="Kitengela")
    r = owner.post(f"{O}/leads/{lead.id}/convert/").json()
    lead.refresh_from_db()
    assert lead.stage == "won" and lead.converted_customer_id == r["customer"]
    assert owner.get(f"{O}/leads/stats/").json()["converted"] >= 1
    assert ops.post(f"{O}/cleanup/", {"criteria": "expired"}, format="json").status_code == 403
    assert "count" in owner.post(f"{O}/cleanup/", {"criteria": "inactive"}, format="json").json()


def test_device_pass_correct_mac_and_users_directory(seeded):
    from apps.ops.models import DeviceBinding

    loc = _venue()
    pkg = loc.packages.order_by("price").first()
    b = DeviceBinding.objects.create(location=loc, mac_address="AA:AA:AA:AA:AA:01", product=pkg, status="active",
                                     expires_at=timezone.now() + timedelta(days=1))
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post(f"{O}/device-pass-tools/correct/", {"code_or_mac": "aa-aa-aa-aa-aa-01", "new_mac": "BB:BB:BB:BB:BB:02"}, format="json")
    assert r.status_code == 200 and r.json()["mac_address"] == "BB:BB:BB:BB:BB:02"
    assert owner.post(f"{O}/device-pass-tools/sync/").status_code == 200
    assert owner.post(f"{O}/access-points/refresh-ips/").status_code == 200
    for tab in ("all", "active", "expired", "hotspot", "pppoe", "static", "new"):
        assert owner.get(f"{O}/users-directory/?tab={tab}").status_code == 200
    assert APIClient().get(f"/api/v1/hotspot/portal/{loc.slug}/").json().get("announcement") is not None


def test_reminders_job_runs(seeded):
    assert isinstance(extras.run_reminders(), dict)
