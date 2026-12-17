"""Top search box: every result opens a page that exists, inside the portal the person is in."""
from pathlib import Path

import pytest

from apps.network.models import Router

from .conftest import login

pytestmark = pytest.mark.django_db
APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "app"


def _route_exists(url):
    """Is there a Next.js page for this path? ([id] folders match anything; (group) folders aren't in the address.)"""
    parts = [p for p in url.split("?")[0].strip("/").split("/") if p]

    def walk(d, rest):
        if not rest:
            return (d / "page.tsx").exists() or any(walk(g, rest) for g in d.iterdir() if g.is_dir() and g.name.startswith("("))
        for c in d.iterdir():
            if not c.is_dir():
                continue
            if c.name.startswith("(") and walk(c, rest):
                return True
            if (c.name == rest[0] or c.name.startswith("[")) and walk(c, rest[1:]):
                return True
        return False

    return walk(APP, parts)


def _search(who, q):
    res = login(f"{who}@demo.netpilot.co.ke").get("/api/v1/core/search/", {"q": q})
    assert res.status_code == 200
    return res.json()["results"]


@pytest.mark.parametrize("q", ["hotspot", "router", "NP26", "254", "home", "TK", "a" * 300, "%", "'; drop", "<b>"])
def test_every_result_opens_a_real_page_in_the_same_portal(seeded, q):
    for r in _search("owner", q):
        assert r["url"].startswith("/admin/"), r
        assert _route_exists(r["url"]), f"no page for {r['url']}"
        for prefix, url in (r.get("alt") or {}).items():
            assert url.startswith(prefix + "/") or url.startswith(prefix + "?"), (prefix, url)
            assert _route_exists(url), f"no page for {url}"


def test_router_opens_in_the_admin_portal_not_network_operations(seeded):
    r = Router.objects.create(name="Search-hotspot-test", host="10.9.9.9", role="hotspot")
    hit = next(x for x in _search("owner", "Search-hotspot") if x["id"] == r.pk and x["type"] == "Router")
    assert hit["url"] == f"/admin/hotspot/routers/{r.pk}" and hit["alt"]["/noc"] == f"/noc/routers/{r.pk}"


def test_results_follow_permissions(seeded):
    kinds = {x["type"] for x in _search("tech", "NP26")} | {x["type"] for x in _search("tech", "254")}
    assert "Payment" not in kinds


def test_one_broken_area_does_not_break_the_search(seeded, monkeypatch):
    from apps.core import search

    bad = ("customers.Customer", "customers.view", ["no_such_field"], "Customer", lambda o: "/x", {})
    monkeypatch.setattr(search, "SEARCH_TARGETS", [bad] + search.SEARCH_TARGETS[1:])
    assert any(x["type"] == "Router" for x in _search("owner", "KTG"))


def test_route_helper_knows_real_and_missing_pages():
    assert _route_exists("/admin/customers/5") and _route_exists("/noc/routers/3") and _route_exists("/market/some-slug")
    assert not _route_exists("/admin/payments/5") and not _route_exists("/admin/support/9")
