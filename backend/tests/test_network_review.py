"""Network review: the overview counts what it says, quiet/sample routers don't look online, the name-lookup check
is honest, restarts need restart rights, and outage messages go by WhatsApp (not SMS)."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network import monitoring
from apps.network.models import MetricSample, NetworkIncident, Router

from .conftest import login

pytestmark = pytest.mark.django_db


def _router(**kw):
    d = dict(name="Real router", host="10.40.0.1", status="online", is_managed=True, last_seen_at=timezone.now(), is_demo=False)
    d.update(kw)
    return Router.objects.create(**d)


def test_overview_online_now_and_paying_are_separate(seeded):
    _router(active_sessions=7)
    _router(name="Quiet real", host="10.40.0.2", active_sessions=50, last_seen_at=timezone.now() - timedelta(days=2))
    o = monitoring.network_overview(hide_samples=True)
    from apps.hotspot.models import HotspotSession
    from apps.subscriptions.models import Subscription

    hs = HotspotSession.objects.filter(status="active").count()
    assert o["active_pppoe_sessions"] == 7  # the quiet router's old count isn't used
    assert o["online_now"] == 7 + hs == o["connected_subscribers"]
    assert o["paying_customers"] == Subscription.objects.filter(status="active").count()
    assert o["routers_online"] == 1 and o["routers_quiet"] == 1 and o["routers_total"] == 2


def test_overview_hides_samples(seeded):
    _router()
    full, real = monitoring.network_overview(), monitoring.network_overview(hide_samples=True)
    assert full["samples"] > 0 and real["routers_total"] == 1 and full["routers_total"] > 1
    assert all(not u["sample"] for u in real["upstream"]) and real["real"] >= 1
    api = login("tech@demo.netpilot.co.ke").get("/api/v1/network/overview/?samples=hide").json()
    assert api["routers_total"] == 1
    rows = login("tech@demo.netpilot.co.ke").get("/api/v1/network/routers/?is_demo=false").json()["results"]
    assert [r["name"] for r in rows] == ["Real router"]


def test_throughput_uses_each_routers_latest_recent_reading(seeded):
    a, b = _router(), _router(name="B", host="10.40.0.3")
    now = timezone.now()
    for src, v, ago in ((a, 10e6, 1), (a, 99e6, 3), (b, 5e6, 2), (b, 500e6, 30)):  # older and stale readings ignored
        MetricSample.objects.create(source_type="router", source_id=src.pk, metric="rx_bps", value=v, recorded_at=now - timedelta(minutes=ago))
    MetricSample.objects.create(source_type="router", source_id=a.pk, metric="tx_bps", value=2e6, recorded_at=now)
    o = monitoring.network_overview(hide_samples=True)
    assert o["network_throughput_bps"] == 15_000_000 and o["upload_bps"] == 2_000_000


def test_name_lookup_check_needs_servers(seeded, monkeypatch):
    from apps.network import mikrotik
    from apps.ops.services import diagnostics

    r = _router()
    real_call = mikrotik.call

    def fake(router, op, *a, **k):
        if op == "read_path" and a and a[0] == "ip/dns":
            return [{"allow-remote-requests": "true"}]
        return real_call(router, op, *a, **k)
    monkeypatch.setattr(mikrotik, "call", fake)
    c = next(x for x in diagnostics(r) if x["check"] == "Router answers name lookups")
    assert c["ok"] is False and c["detail"] == "no name servers set" and "1.1.1.1" in c["fix"]


def test_router_restart_needs_restart_rights(seeded):
    r = Router.objects.filter(is_demo=True).first()
    assert login("ops@demo.netpilot.co.ke").post(f"/api/v1/ops/routers/{r.id}/reboot/").status_code == 403
    assert login("tech@demo.netpilot.co.ke").post(f"/api/v1/ops/routers/{r.id}/reboot/").status_code == 403
    assert login("noc@demo.netpilot.co.ke").post(f"/api/v1/ops/routers/{r.id}/reboot/").status_code == 200


def test_router_choices_mark_samples_and_list_real_first(seeded):
    _router(name="Zeta real")
    rows = login("support@demo.netpilot.co.ke").get("/api/v1/network/router-choices/").json()["results"]
    assert rows[0]["name"] == "Zeta real" and rows[0]["sample"] is False and any(x["sample"] for x in rows)


def test_outage_messages_go_by_whatsapp_not_sms(seeded):
    from apps.notifications.models import NotificationDelivery
    from apps.subscriptions.models import Subscription

    r = _router(name="Mast router")
    sub = Subscription.objects.filter(status="active").first()
    Subscription.objects.filter(pk=sub.pk).update(router=r)
    inc = NetworkIncident.objects.create(reference="INC-T1", title="Mast down", started_at=timezone.now())
    inc.affected_routers.add(r)
    last = NotificationDelivery.objects.order_by("-id").values_list("id", flat=True).first() or 0
    monitoring.notify_incident(inc, "service_interruption")
    chans = set(NotificationDelivery.objects.filter(id__gt=last, user=sub.customer.user).values_list("channel", flat=True))
    assert chans and "sms" not in chans and chans <= {"whatsapp", "in_app", "push"}


def test_incident_edit_and_updates_need_manage(seeded):
    tech = login("tech@demo.netpilot.co.ke")
    assert tech.post("/api/v1/network/incidents/", {"title": "x", "started_at": timezone.now().isoformat()}, format="json").status_code == 403
