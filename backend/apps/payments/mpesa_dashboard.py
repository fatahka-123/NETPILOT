"""M-Pesa overview for NetPilot Pay & Finance: collections, payment states, and what needs reconciling."""
from datetime import timedelta

from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone
from rest_framework import permissions, response, views
from rest_framework.exceptions import PermissionDenied

from .income import TEST_MONEY, can_see, show_samples
from .models import Payment, PaymentCallback, Refund
from .mpesa_config import active_environment, resolve

MPESA = ("mpesa_stk", "mpesa_c2b")


def _money(qs):
    return str(qs.aggregate(t=Sum("amount"))["t"] or 0)


class MpesaOverviewView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if not request.user.has_code("payments.view"):
            raise PermissionDenied("You don't have access to payment reports.")
        now = timezone.localtime()
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week = day - timedelta(days=day.weekday())
        month = day.replace(day=1)
        env = request.query_params.get("environment") or ""
        pays = Payment.objects.filter(method__in=MPESA)
        if env:
            pays = pays.filter(environment=env)
        elif not show_samples():
            pays = pays.exclude(TEST_MONEY)  # choose Sandbox or Demo above to look at test payments
        done = pays.filter(status__in=["completed", "refunded", "partially_refunded"])
        wait = timedelta(minutes=resolve("live")["timeout_minutes"])
        flags = {
            "stuck_awaiting_confirmation": pays.filter(status="processing", created_at__lt=timezone.now() - wait).count(),
            "needs_review": pays.filter(status="review").count(),
            "missing_callbacks": pays.filter(verification_method="stk_query_missing_callback").count(),
            "unmatched_paybill": pays.filter(status="unmatched").count(),
            "activation_retrying": pays.filter(provisioning_status="retrying").count(),
            "activation_failed": pays.filter(provisioning_status="failed").count(),
            "fulfilment_errors": done.exclude(fulfilment_error="").filter(fulfilled_at__isnull=True).count(),
            "duplicate_callbacks_30d": PaymentCallback.objects.filter(is_duplicate=True, received_at__gte=timezone.now() - timedelta(days=30)).count(),
            "unknown_callbacks_30d": PaymentCallback.objects.filter(processing_error="No matching payment",
                                                                    received_at__gte=timezone.now() - timedelta(days=30)).count(),
            "rejected_callbacks_30d": PaymentCallback.objects.filter(token_valid=False, received_at__gte=timezone.now() - timedelta(days=30)).count(),
        }
        see = can_see(request.user)  # company totals; single payments stay visible to everyone who handles them
        counts = dict(pays.values_list("status").annotate(n=Count("id")))
        return response.Response({
            "environment": active_environment(), "filter_environment": env or "all",
            "money_visible": see, **({"collected": {"today": _money(done.filter(created_at__gte=day)), "this_week": _money(done.filter(created_at__gte=week)),
                          "this_month": _money(done.filter(created_at__gte=month))}} if see else {}),
            "counts": {"successful": counts.get("completed", 0) + counts.get("refunded", 0) + counts.get("partially_refunded", 0),
                       "pending": counts.get("processing", 0) + counts.get("pending", 0),
                       "failed": counts.get("failed", 0), "cancelled": counts.get("cancelled", 0),
                       "timed_out": counts.get("timeout", 0), "needs_review": counts.get("review", 0),
                       "unmatched": counts.get("unmatched", 0)},
            **({"refunds_total": str(Refund.objects.filter(status="completed", payment__in=done).aggregate(t=Sum("amount"))["t"] or 0),
                "average_payment": str(round(done.aggregate(a=Avg("amount"))["a"] or 0, 2))} if see else {}),
            "flags": flags, "attention_total": sum(v for k, v in flags.items() if not k.endswith("_30d")),
            "recent_problems": [
                {"id": p.id, "reference": p.reference, "status": p.status, "provisioning_status": p.provisioning_status,
                 "amount": str(p.amount), "phone": p.phone, "account": p.customer.account_number if p.customer else None,
                 "reason": p.fulfilment_error or p.provisioning_error or p.result_description, "created_at": p.created_at}
                for p in pays.filter(Q(status__in=["review", "failed", "timeout", "unmatched"]) |
                                     Q(provisioning_status__in=["retrying", "failed"]))
                .select_related("customer").order_by("-created_at")[:15]],
        })
