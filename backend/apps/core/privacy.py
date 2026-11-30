"""Data-subject request fulfilment (Kenya Data Protection Act, 2019)."""
import json

from django.core.files.base import ContentFile
from django.utils import timezone

from .audit import audit


def collect_user_data(user):
    data = {"account": {"email": user.email, "phone": user.phone, "name": user.get_full_name(),
                        "role": user.role, "joined": user.date_joined.isoformat()}}
    customer = getattr(user, "customer", None)
    if customer:
        data["customer"] = {"account_number": customer.account_number, "type": customer.customer_type,
                            "status": customer.status}
        data["subscriptions"] = list(customer.subscriptions.values("package__name", "status", "starts_at", "expires_at"))
        data["payments"] = list(customer.payments.values("amount", "status", "mpesa_receipt", "created_at"))
        data["tickets"] = list(customer.tickets.values("number", "subject", "status", "created_at"))
    return json.loads(json.dumps(data, default=str))


def fulfil_request(req, handler):
    if req.request_type == "export":
        payload = json.dumps(collect_user_data(req.user), indent=2)
        req.export_file.save(f"export-{req.user.pk}-{timezone.now():%Y%m%d}.json", ContentFile(payload), save=False)
    elif req.request_type == "deletion":
        # Financial records are retained per legal obligations; personal identifiers are anonymised.
        u = req.user
        u.first_name, u.last_name = "Deleted", "User"
        u.email = f"deleted-{u.pk}@invalid.netpilot"
        u.phone = ""
        u.is_active = False
        u.set_unusable_password()
        u.save()
    req.status = "completed"
    req.handled_by = handler
    req.completed_at = timezone.now()
    req.save()
    audit(f"privacy.{req.request_type}", category="data_access", target=req)
