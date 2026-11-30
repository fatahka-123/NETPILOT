"""Spec §26.F — basic performance guards (query counts / response time on core endpoints)."""
import time

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext


@pytest.mark.django_db
def test_core_endpoints_fast_and_bounded(seeded, as_user):
    o = as_user("owner")
    for url, max_q in [("/api/v1/customers/customers/", 80), ("/api/v1/subscriptions/subscriptions/", 80),
                       ("/api/v1/payments/payments/", 60), ("/api/v1/network/overview/", 60)]:
        with CaptureQueriesContext(connection) as ctx:
            t = time.perf_counter()
            assert o.get(url).status_code == 200
            elapsed = time.perf_counter() - t
        assert len(ctx.captured_queries) <= max_q, f"{url}: {len(ctx.captured_queries)} queries"
        assert elapsed < 2.0, f"{url} took {elapsed:.2f}s"


@pytest.mark.django_db
def test_background_jobs_run(seeded):
    from apps.hotspot.services import expire_sessions
    from apps.network.tasks import poll_all_routers, poll_starlink_terminals
    from apps.payments.tasks import reconcile_pending_payments
    from apps.subscriptions.services import process_expirations

    poll_all_routers()
    poll_starlink_terminals()
    assert isinstance(process_expirations(), dict)
    reconcile_pending_payments()
    expire_sessions()
