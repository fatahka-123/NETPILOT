"""Global search across modules, filtered by the caller's permissions.

Every result opens a page that exists. ``url`` is the page in the Admin Command Centre; ``alt`` gives the same thing
inside another portal (Network Operations, Support desk), so searching never moves someone into a different portal.
"""
import logging
from urllib.parse import quote

from django.apps import apps
from django.db.models import Q

log = logging.getLogger(__name__)


def _q(v):
    return quote(str(v or ""), safe="")


# (model label, permission code, search fields, kind, admin url(obj), other portals {prefix: url(obj)})
SEARCH_TARGETS = [
    ("customers.Customer", "customers.view", ["account_number", "user__first_name", "user__last_name", "user__email", "user__phone"],
     "Customer", lambda o: f"/admin/customers/{o.pk}",
     {"/noc": lambda o: f"/noc/customers/{o.pk}", "/support-desk": lambda o: f"/support-desk/customers/{o.pk}"}),
    ("subscriptions.Subscription", "subscriptions.view", ["customer__account_number", "package__name", "pppoe__username"],
     "Subscription", lambda o: f"/admin/customers/{o.customer_id}",
     {"/noc": lambda o: f"/noc/customers/{o.customer_id}", "/support-desk": lambda o: f"/support-desk/customers/{o.customer_id}"}),
    ("payments.Payment", "payments.view", ["mpesa_receipt", "reference", "phone"],
     "Payment", lambda o: f"/admin/finance?tab=payments&in=payments&q={_q(o.mpesa_receipt or o.reference)}", {}),
    ("network.Router", "network.view", ["name", "host", "serial_number"],
     "Router", lambda o: f"/admin/hotspot/routers/{o.pk}",
     {"/noc": lambda o: f"/noc/routers/{o.pk}", "/support-desk": lambda o: f"/support-desk/routers/{o.pk}"}),
    ("support.Ticket", "support.view", ["number", "subject"],
     "Ticket", lambda o: f"/admin/ops/support-tickets?ticket={o.pk}", {"/support-desk": lambda o: f"/support-desk?ticket={o.pk}"}),
    ("market.Listing", "market.manage", ["name", "sku"],
     "Product", lambda o: f"/admin/ecosystem?tab=market&in=listings&q={_q(o.name)}", {}),
    ("market.Vendor", "market.manage", ["business_name"],
     "Vendor", lambda o: f"/admin/ecosystem?tab=market&in=vendors&q={_q(o.business_name)}", {}),
    ("academy.Course", "academy.manage", ["title"],
     "Course", lambda o: f"/admin/ecosystem?tab=academy&in=courses&q={_q(o.title)}", {}),
    ("network.NetworkIncident", "network.view", ["title", "reference"],
     "Network incident", lambda o: f"/admin/ops/incidents?q={_q(o.title)}", {"/noc": lambda o: f"/noc/incidents?q={_q(o.title)}"}),
]


def global_search(user, term, limit=8):
    term = (term or "").strip()[:100]
    if len(term) < 2:
        return []
    results = []
    for label, code, fields, kind, url, alt in SEARCH_TARGETS:
        if not user.has_code(code):
            continue
        try:
            model = apps.get_model(label)
            q = Q()
            for f in fields:
                q |= Q(**{f"{f}__icontains": term})
            for obj in model.objects.filter(q)[:limit]:
                results.append({"type": kind, "id": obj.pk, "label": str(obj), "url": url(obj),
                                "alt": {prefix: f(obj) for prefix, f in alt.items()}})
        except Exception:  # noqa: BLE001 — one broken area must never break the whole search box
            log.exception("Global search failed for %s", label)
    return results
