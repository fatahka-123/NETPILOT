"""RADIUS server setup: one-time code, registration from the server, sync with its own token, router tunnel keys,
test before live, owner-only, nothing secret shown to others."""
import subprocess

import pytest

from apps.core.models import AuditLog, IntegrationConfig
from apps.network import radius_server
from apps.network.models import Router

from .conftest import login

pytestmark = pytest.mark.django_db
B = "/api/v1/network/radius-server/"
KEY = subprocess.run(["bash", "-c", "command -v wg >/dev/null && wg genkey | wg pubkey || echo 'hBVYcdj9Hvm8n5mx6CtTfEZbEYB7bm7mpPpXH7r1HhU='"],
                     capture_output=True, text=True).stdout.strip()


def _enrol(client, code, **extra):
    body = {"code": code, "database_url": "postgres://netpilot_writer:pw@203.0.113.7:5432/radius?sslmode=require",
            "nas_secret": "s" * 40, "public_ip": "203.0.113.7", "wg_public_key": KEY, "version": "1.0", **extra}
    return client.post(B + "enroll/", body, format="json")


def test_full_setup_flow(seeded):
    from rest_framework.test import APIClient

    owner = login("owner@demo.netpilot.co.ke")
    noc = login("noc@demo.netpilot.co.ke")
    script = APIClient().get(B + "install.sh")
    assert script.status_code == 200 and b"FreeRADIUS" in script.content and b"enroll/" in script.content
    assert noc.post(B + "manage/enrolment/").status_code == 403
    e = owner.post(B + "manage/enrolment/").json()
    assert e["command"].endswith(e["code"]) and "install.sh | sudo bash -s --" in e["command"]
    anon = APIClient()
    assert _enrol(anon, "wrong-code").status_code == 403
    assert _enrol(anon, e["code"], wg_public_key="nope").status_code == 400
    r = _enrol(anon, e["code"])
    assert r.status_code == 201
    token = r.json()["token"]
    assert _enrol(anon, e["code"]).status_code == 403  # used up
    row = IntegrationConfig.objects.get(kind="freeradius")
    assert "s" * 40 not in row._secrets and "pw@" not in row._secrets  # encrypted at rest
    assert radius_server.database_url().endswith("sslmode=require") and radius_server.nas_secret() == "s" * 40
    assert radius_server.public_host() == "10.88.0.1"  # tunnel only unless PUBLIC_RADIUS
    # the router setup script now carries the real server address and key
    r1 = Router.objects.first()
    # sync with a bad / good token
    assert anon.post(B + "sync/", {}, format="json", HTTP_AUTHORIZATION="Bearer nope").status_code == 401
    s = anon.post(B + "sync/", {"freeradius": True, "postgres": True, "peers_up": 0}, format="json", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert s.status_code == 200 and s.json()["peers"] == []
    # router key: validated, then handed to the server
    assert owner.post(B + "manage/router-key/", {"router": r1.pk, "public_key": "not-a-key"}, format="json").status_code == 400
    assert owner.post(B + "manage/router-key/", {"router": r1.pk, "public_key": KEY}, format="json").status_code == 200
    peers = anon.post(B + "sync/", {}, format="json", HTTP_AUTHORIZATION=f"Bearer {token}").json()["peers"]
    assert peers == [{"public_key": KEY, "address": radius_server.tunnel_address(r1), "name": r1.name}]
    st = owner.get(B).json()
    assert st["registered"] and st["online"] and st["nas_secret"] == "s" * 40
    ns = noc.get(B).json()
    assert ns["registered"] and ns["nas_secret"] == ""  # only the owner sees the secret
    # can't go live before a successful test; the test here can't reach 203.0.113.7
    assert owner.post(B + "manage/live/").status_code == 400
    assert owner.post(B + "manage/test/").status_code == 400
    assert noc.post(B + "manage/live/").status_code == 403
    for a in AuditLog.objects.filter(action__startswith="network.radius"):
        assert "s" * 40 not in str(a.metadata) + str(a.changes)


def test_router_script_uses_registered_server(seeded):
    from apps.network import router_setup

    owner = login("owner@demo.netpilot.co.ke")
    code = owner.post(B + "manage/enrolment/").json()["code"]
    from rest_framework.test import APIClient

    assert _enrol(APIClient(), code).status_code == 201
    r = Router.objects.first()
    text = str(router_setup.core_router_script(r))
    assert "203.0.113.7" in text and KEY in text


def test_valid_wg_key():
    assert radius_server.valid_wg_key(KEY)
    assert not radius_server.valid_wg_key("abc") and not radius_server.valid_wg_key(KEY[:-2] + "!=")
