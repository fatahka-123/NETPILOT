from rest_framework import response, views

from apps.core.api import HasCode
from apps.core.numbers import to_int
from apps.core.reports import export
from apps.payments.income import can_see

from .services import business_intelligence, executive_dashboard

REPORTS = {
    "customers": ("customers.view", lambda: __import__("apps.customers.models", fromlist=["Customer"]).Customer.objects.all(),
                  ["Account", "Name", "Type", "Status", "Joined"],
                  lambda c: (c.account_number, c.display_name, c.customer_type, c.status, c.created_at.date())),
    "subscriptions": ("subscriptions.view", lambda: __import__("apps.subscriptions.models", fromlist=["Subscription"]).Subscription.objects.select_related("customer", "package"),
                      ["Account", "Package", "Status", "Expires"],
                      lambda s: (s.customer.account_number, s.package.name, s.status, s.expires_at)),
    "financial": ("finance.view", lambda: __import__("apps.payments.models", fromlist=["Payment"]).Payment.objects.filter(status="completed"),
                  ["Date", "Reference", "Receipt", "Purpose", "Amount"],
                  lambda p: (p.verified_at, p.reference, p.mpesa_receipt, p.purpose, p.amount)),
    "network": ("network.view", lambda: __import__("apps.network.models", fromlist=["Router"]).Router.objects.all(),
                ["Router", "Role", "Status", "CPU", "Memory", "Sessions"],
                lambda r: (r.name, r.role, r.status, r.cpu_load, r.memory_used_percent, r.active_sessions)),
    "support": ("support.view", lambda: __import__("apps.support.models", fromlist=["Ticket"]).Ticket.objects.all(),
                ["Number", "Category", "Priority", "Status", "Opened", "Resolved"],
                lambda t: (t.number, t.category, t.priority, t.status, t.created_at, t.resolved_at)),
    "marketing": ("notifications.manage", lambda: __import__("apps.notifications.models", fromlist=["Broadcast"]).Broadcast.objects.all(),
                  ["Title", "Segment", "Status", "Recipients", "Sent"],
                  lambda b: (b.title, b.segment, b.status, b.recipients, b.sent_at)),
}


class ExecutiveDashboardView(views.APIView):
    permission_classes = [HasCode.of("dashboard.view")]

    def get(self, request):
        return response.Response(executive_dashboard(show_money=can_see(request.user)))


class BusinessIntelligenceView(views.APIView):
    permission_classes = [HasCode.of("ai.business", "finance.view")]

    def get(self, request):
        return response.Response(business_intelligence(to_int(request.query_params.get("days"), 90)))


class ReportView(views.APIView):
    """Reporting engine: /analytics/reports/<kind>/?format_type=csv|pdf"""

    def get(self, request, kind):
        if kind not in REPORTS:
            return response.Response({"available": list(REPORTS)}, status=404)
        code, qs, headers, row = REPORTS[kind]
        if not request.user.has_code(code):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied()
        from apps.core.audit import audit

        audit(f"report.{kind}", category="data_access")
        return export(request, f"{kind}-report", f"{kind.title()} report", headers, (row(o) for o in qs()[:20000]))
