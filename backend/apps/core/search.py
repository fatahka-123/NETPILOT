"""Global search across modules, filtered by the caller's permissions."""
from django.apps import apps
from django.db.models import Q

# (model label, permission code, search fields, display fields, portal route template)
SEARCH_TARGETS = [
    ("customers.Customer", "customers.view", ["account_number", "user__first_name", "user__last_name", "user__email", "user__phone"], "Customer", "/admin/customers/{pk}"),
    ("subscriptions.Subscription", "subscriptions.view", ["customer__account_number", "package__name", "pppoe__username"], "Subscription", "/admin/subscriptions/{pk}"),
    ("payments.Payment", "payments.view", ["mpesa_receipt", "reference", "phone"], "Payment", "/admin/payments/{pk}"),
    ("network.Router", "network.view", ["name", "host", "serial_number"], "Router", "/noc/routers/{pk}"),
    ("support.Ticket", "support.view", ["number", "subject"], "Ticket", "/admin/support/{pk}"),
    ("market.Order", "market.manage", ["number"], "Order", "/market/admin/orders/{pk}"),
    ("market.Listing", "market.manage", ["name", "sku"], "Product", "/market/listings/{pk}"),
    ("market.Vendor", "market.manage", ["business_name"], "Vendor", "/market/admin/vendors/{pk}"),
    ("academy.Course", "academy.manage", ["title"], "Course", "/learn/courses/{pk}"),
    ("network.NetworkIncident", "network.view", ["title", "reference"], "Network incident", "/noc/incidents/{pk}"),
]


def global_search(user, term, limit=8):
    term = (term or "").strip()
    if len(term) < 2:
        return []
    results = []
    for label, code, fields, kind, route in SEARCH_TARGETS:
        if not user.has_code(code):
            continue
        model = apps.get_model(label)
        q = Q()
        for f in fields:
            q |= Q(**{f"{f}__icontains": term})
        for obj in model.objects.filter(q)[:limit]:
            results.append({"type": kind, "id": obj.pk, "label": str(obj), "url": route.format(pk=obj.pk)})
    return results
