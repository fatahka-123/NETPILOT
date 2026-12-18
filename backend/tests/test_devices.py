"""Devices: one list of every network device with health and performance; read-only; filters; permissions."""
import pytest
from django.utils import timezone

from apps.network.models import AccessPoint, CustomerRouter, Router, StarlinkTerminal
from apps.ops.models import OpticalUnit

from .conftest import login

pytestmark = pytest.mark.django_db
D = "/api/v1/ops/devices/"


def test_devices_list_and_summary(seeded):
    r = Router.objects.first()
    Router.objects.filter(pk=r.pk).update(status="online", cpu_load=95, memory_used_percent=40, last_seen_at=timezone.now())
    StarlinkTerminal.objects.create(name="Dish A", status="online", last_seen_at=timezone.now(),
                                    latest_metrics={"latency_ms": 300, "packet_loss_percent": 0.2, "downlink_throughput_bps": 150e6})
    AccessPoint.objects.create(name="AP Mall", status="offline", max_clients=10, connected_clients=0)
    CustomerRouter.objects.create(serial_number="SN-1", state="in_stock")
    OpticalUnit.objects.create(serial="HWTC0001", status="los")
    c = login("noc@demo.netpilot.co.ke")
    d = c.get(D).json()
    types = {s["type"]: s for s in d["summary"]}
    assert set(types) == {"starlink", "router", "access_point", "customer_router", "onu", "tr069", "olt", "controller",
                          "wireless_link", "switch", "ups"}
    rows = {x["key"]: x for x in d["results"]}
    rr = rows[f"router-{r.pk}"]
    assert rr["health"] == "warning" and "CPU 95%" in rr["problem"] and ["CPU", "95%"] in [list(m) for m in rr["metrics"]]
    dish = next(x for x in d["results"] if x["name"] == "Dish A")
    assert dish["health"] == "warning" and "Slow" in dish["problem"]
    assert next(x for x in d["results"] if x["name"] == "HWTC0001")["problem"].startswith("Fibre cut")
    assert d["results"][0]["health"] == "offline"  # problems first
    assert all(x["type"] == "access_point" for x in c.get(D + "?type=access_point").json()["results"])
    assert all(x["health"] == "offline" for x in c.get(D + "?health=offline").json()["results"])
    assert [x["name"] for x in c.get(D + "?q=dish a").json()["results"]] == ["Dish A"]
    assert c.get(D + "?type=toaster").status_code == 400
    assert c.post(D, {}).status_code == 405  # read-only
    assert login("customer@demo.netpilot.co.ke").get(D).status_code == 403
    assert login("owner@demo.netpilot.co.ke").get(D).status_code == 200
