"""The hosting platform's health check must say 'down' when the database or the web front end is down."""
import socket

import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


def test_health_ok_and_web_front_end_down_is_503(monkeypatch):
    c = APIClient()
    r = c.get("/health/")
    assert r.status_code == 200 and r.json()["database"] == "ok"

    def refuse(*a, **k):
        raise OSError("connection refused")

    monkeypatch.setattr(socket, "create_connection", refuse)
    r = c.get("/health/?web=1")
    assert r.status_code == 503 and r.json()["web"] == "error"
