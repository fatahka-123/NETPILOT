"""Spec §26.D — support workflow."""
import pytest

from apps.notifications.models import Notification


@pytest.mark.django_db
def test_ticket_workflow(seeded, as_user):
    c = as_user("customer")
    r = c.post("/api/v1/support/tickets/", {"subject": "No internet", "description": "Since morning", "category": "no_internet",
                                            "attach_diagnostics": True}, format="json")
    assert r.status_code == 201, r.content
    t = r.json()
    assert t["assigned_to"] and t["diagnostic_report"]
    agent = as_user("support")
    assert agent.post(f"/api/v1/support/tickets/{t['id']}/reply/", {"body": "Checking your link now"}, format="json").status_code == 201
    from apps.accounts.models import User

    u = User.objects.get(email="customer@demo.netpilot.co.ke")
    assert Notification.objects.filter(user=u, code="ticket_update").exists()
    agent.post(f"/api/v1/support/tickets/{t['id']}/reply/", {"body": "internal", "is_internal": True}, format="json")
    msgs = c.get(f"/api/v1/support/tickets/{t['id']}/").json()["messages"]
    assert all(not m["is_internal"] for m in msgs)
    assert agent.post(f"/api/v1/support/tickets/{t['id']}/set_status/", {"status": "resolved", "summary": "Realigned CPE"},
                      format="json").status_code == 200
    r = c.post(f"/api/v1/support/tickets/{t['id']}/rate/", {"rating": 5, "comment": "Fast!"}, format="json")
    assert r.json()["satisfaction_rating"] == 5 and r.json()["status"] == "closed"
