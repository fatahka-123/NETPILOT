"""
AI tool registry.

Safety model (spec §05.G):
  * A tool runs with the *caller's* permissions — the AI can never do more than the user could.
  * Customer tools take no customer identifier: they always act on the signed-in user's own account,
    so prompt injection cannot reach another customer's data.
  * Read-only tools execute directly. Permitted workflows (e.g. opening a ticket) execute and are logged.
  * High-impact tools (network configuration) only create a *proposal* (ConfigChange pending approval)
    — they never change the network. Results clearly say "proposed", not "done".
"""
from decimal import Decimal

from django.utils import timezone

from .models import AIToolExecution


class Tool:
    def __init__(self, name, description, params, handler, *, assistants, permission=None, customer_only=False,
                 kind="read"):
        self.name, self.description, self.params, self.handler = name, description, params, handler
        self.assistants, self.permission, self.customer_only, self.kind = set(assistants), permission, customer_only, kind

    def allowed(self, user):
        if self.customer_only:
            return hasattr(user, "customer")
        return self.permission is None or user.has_code(self.permission)

    def schema(self):
        return {"name": self.name, "description": self.description,
                "input_schema": {"type": "object", "properties": self.params, "required": getattr(self, "required", [])}}


REGISTRY = {}


def tool(name, description, params=None, **kw):
    def deco(fn):
        clean = {k: {kk: vv for kk, vv in v.items() if kk != "required_"} for k, v in (params or {}).items()}
        t = Tool(name, description, clean, fn, **kw)
        t.required = [k for k, v in (params or {}).items() if v.get("required_")]
        REGISTRY[name] = t
        return fn
    return deco


def _jsonable(v):
    if isinstance(v, Decimal):
        return float(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def tools_for(user, assistant):
    return [t for t in REGISTRY.values() if assistant in t.assistants and t.allowed(user)]


def execute(user, name, args, conversation=None):
    t = REGISTRY.get(name)
    if t is None:
        return {"error": f"Unknown tool {name}"}
    if not t.allowed(user):
        AIToolExecution.objects.create(conversation=conversation, user=user, tool=name, arguments=args, status="denied")
        return {"error": "You don't have permission for this action."}
    try:
        result = _jsonable(t.handler(user, **(args or {})))
        status = {"read": "completed", "workflow": "executed", "proposal": "proposed"}[t.kind]
    except TypeError as exc:
        result, status = {"error": f"Invalid arguments: {exc}"}, "error"
    except Exception as exc:  # noqa: BLE001
        result, status = {"error": str(exc)[:300]}, "error"
    AIToolExecution.objects.create(conversation=conversation, user=user, tool=name, arguments=_jsonable(args or {}),
                                   result_summary=result if len(str(result)) < 4000 else {"truncated": True},
                                   status=status, requires_approval=t.kind == "proposal",
                                   linked_object=str(result.get("linked_object", "")) if isinstance(result, dict) else "")
    if t.kind != "read":
        from apps.core.audit import audit

        audit(f"ai.{name}", category="ai", actor=user, metadata={"status": status, "args": _jsonable(args or {})})
    return result


# ------------------------------------------------------------------ customer tools
@tool("get_my_account", "Get the signed-in customer's account summary, active subscription and balance.",
      assistants=["customer"], customer_only=True)
def get_my_account(user):
    from apps.payments.wallet import wallet_balance

    c = user.customer
    sub = c.subscriptions.filter(status__in=["active", "grace", "suspended", "expired"]).select_related("package__internet").first()
    return {"account_number": c.account_number, "status": c.status, "credit_balance": wallet_balance(c),
            "subscription": None if not sub else {
                "package": sub.package.name, "status": sub.status, "expires_at": sub.expires_at,
                "price": sub.package.price, "period": sub.package.billing_period,
                "speed_mbps": getattr(getattr(sub.package, "internet", None), "download_mbps", None)}}


@tool("get_my_payments", "List the signed-in customer's recent payments.", assistants=["customer"], customer_only=True)
def get_my_payments(user):
    return {"payments": list(user.customer.payments.order_by("-created_at").values(
        "reference", "amount", "status", "mpesa_receipt", "purpose", "created_at")[:10])}


@tool("explain_latest_invoice", "Explain the customer's latest invoice line by line.", assistants=["customer"], customer_only=True)
def explain_latest_invoice(user):
    inv = user.customer.invoices.exclude(status="void").order_by("-issue_date").first()
    if not inv:
        return {"message": "No invoices on this account. Prepaid M-Pesa purchases have receipts instead."}
    return {"number": inv.number, "status": inv.status, "due_date": inv.due_date, "subtotal": inv.subtotal,
            "vat": inv.tax_amount, "total": inv.total, "paid": inv.amount_paid, "balance": inv.balance,
            "lines": [{"description": l.description, "qty": l.quantity, "unit_price": l.unit_price} for l in inv.lines.all()]}


@tool("list_packages", "List available internet packages with prices and speeds.",
      {"audience": {"type": "string", "description": "residential, business, student or gaming"}},
      assistants=["customer", "business", "marketing"])
def list_packages(user, audience=None):
    from apps.catalog.models import Product

    qs = Product.objects.filter(category="internet", is_active=True, is_public=True).select_related("internet")
    if audience:
        qs = qs.filter(audience__in=[audience, "all"])
    return {"packages": [{"id": p.id, "name": p.name, "price": p.price, "period": p.billing_period,
                          "download_mbps": p.internet.download_mbps if hasattr(p, "internet") else None,
                          "upload_mbps": p.internet.upload_mbps if hasattr(p, "internet") else None,
                          "description": p.description[:200]} for p in qs[:20]]}


@tool("run_my_diagnostics", "Run the automatic connection troubleshooting checks on the customer's own connection.",
      assistants=["customer"], customer_only=True)
def run_my_diagnostics(user):
    from apps.network.diagnostics import run_diagnostics

    sub = user.customer.subscriptions.filter(status__in=["active", "grace", "suspended", "expired"]).first()
    if not sub:
        return {"message": "No internet subscription found on this account."}
    return run_diagnostics(sub)


@tool("open_support_ticket", "Open a support ticket for the signed-in customer (a permitted workflow).",
      {"subject": {"type": "string", "required_": True}, "description": {"type": "string", "required_": True},
       "category": {"type": "string", "enum": ["no_internet", "slow", "intermittent", "billing", "router", "account", "other"]}},
      assistants=["customer"], customer_only=True, kind="workflow")
def open_support_ticket(user, subject, description, category="other"):
    from apps.support.services import open_ticket

    t = open_ticket(customer=user.customer, subject=subject, description=f"{description}\n\n(Opened via NetPilot AI assistant)",
                    category=category, channel="ai", author=user)
    return {"ticket_number": t.number, "status": t.status, "linked_object": f"support.Ticket:{t.pk}"}


@tool("escalate_to_human", "Hand the conversation to a human customer-service agent via live chat.",
      {"topic": {"type": "string"}}, assistants=["customer"], customer_only=True, kind="workflow")
def escalate_to_human(user, topic=""):
    from apps.support.models import ChatSession

    s = ChatSession.objects.create(customer_user=user, topic=topic[:200])
    from apps.notifications.services import notify_staff

    notify_staff("support.manage", "generic", {"title": "Customer waiting in live chat", "body": topic[:120]})
    return {"chat_session": s.id, "message": "A customer service agent will join shortly.", "linked_object": f"support.ChatSession:{s.pk}"}


@tool("search_knowledge_base", "Search NetPilot help articles, FAQs, manuals and procedures.",
      {"query": {"type": "string", "required_": True}},
      assistants=["customer", "network", "technician", "business", "learning"])
def search_knowledge_base(user, query):
    from .knowledge import search

    return {"results": search(query, user)}


@tool("recommend_package", "Recommend a package from declared needs (people, devices, streaming, gaming, remote work).",
      {"household_members": {"type": "integer"}, "devices": {"type": "integer"}, "streaming": {"type": "string", "enum": ["none", "sd", "hd", "4k"]},
       "gaming": {"type": "boolean"}, "remote_work": {"type": "boolean"}}, assistants=["customer"])
def recommend_package(user, household_members=1, devices=2, streaming="hd", gaming=False, remote_work=False):
    from apps.catalog.services import recommend_packages

    return recommend_packages(household_members=household_members, devices=devices, streaming=streaming, gaming=gaming,
                              remote_work=remote_work)


# ------------------------------------------------------------------ network tools
@tool("network_overview", "Current network status: routers, sessions, upstream, alerts.", assistants=["network", "business"],
      permission="network.view")
def network_overview(user):
    from apps.network.monitoring import network_overview as ov

    return ov()


@tool("list_open_alerts", "List open network alerts.", assistants=["network", "technician"], permission="network.view")
def list_open_alerts(user):
    from apps.network.models import NetworkAlert

    return {"alerts": list(NetworkAlert.objects.filter(resolved_at__isnull=True).values(
        "id", "kind", "severity", "message", "router__name", "created_at")[:30])}


@tool("analyze_network_anomalies", "Detect abnormal routers, congestion, unusual bandwidth and repeated disconnections.",
      assistants=["network"], permission="ai.network")
def analyze_network_anomalies(user):
    from .predictive import network_anomalies

    return network_anomalies()


@tool("forecast_bandwidth", "Forecast bandwidth demand and peak hours.", {"days": {"type": "integer"}},
      assistants=["network", "business"], permission="ai.network")
def forecast_bandwidth(user, days=30):
    from .predictive import bandwidth_forecast

    return bandwidth_forecast(days)


@tool("incident_history", "Summarise recent network incidents.", {"days": {"type": "integer"}},
      assistants=["network", "technician"], permission="network.view")
def incident_history(user, days=30):
    from datetime import timedelta

    from apps.network.models import NetworkIncident

    qs = NetworkIncident.objects.filter(started_at__gte=timezone.now() - timedelta(days=days))
    return {"incidents": list(qs.values("reference", "title", "severity", "status", "started_at", "resolved_at",
                                        "root_cause", "affected_customer_count")[:30])}


@tool("propose_router_config_change", "PROPOSE (not apply) a router configuration change; a human must approve it.",
      {"router_id": {"type": "integer", "required_": True},
       "change_type": {"type": "string", "enum": ["ensure_ppp_profile", "ensure_hotspot_profile"], "required_": True},
       "payload": {"type": "object", "required_": True}, "reason": {"type": "string", "required_": True}},
      assistants=["network"], permission="ai.network", kind="proposal")
def propose_router_config_change(user, router_id, change_type, payload, reason):
    from apps.network.changes import validate_change
    from apps.network.models import ConfigChange, Router

    validate_change(change_type, payload)
    router = Router.objects.get(pk=router_id)
    c = ConfigChange.objects.create(router=router, change_type=change_type, payload=payload, description=f"AI proposal: {reason}"[:255],
                                    is_disruptive=True, requested_by=user, requested_via_ai=True, status="pending_approval")
    return {"proposal_id": c.id, "status": "pending_approval",
            "message": "Proposal recorded. Nothing has been changed on the router — a network administrator must approve and apply it.",
            "linked_object": f"network.ConfigChange:{c.pk}"}


# ------------------------------------------------------------------ business tools
@tool("financial_summary", "Revenue, MRR, collections, payment success, expenses and net operating income.",
      {"days": {"type": "integer"}}, assistants=["business"], permission="ai.business")
def financial_summary(user, days=30):
    from apps.payments.analytics import financial_summary as fs

    return fs(days)


@tool("business_kpis", "Customer acquisition, churn, ARPU, lifetime value and support performance.",
      assistants=["business", "marketing"], permission="ai.business")
def business_kpis(user):
    from apps.analytics.services import business_intelligence

    return business_intelligence()


@tool("churn_risk_customers", "List customers with the highest cancellation risk and the signals behind it.",
      assistants=["business", "marketing"], permission="ai.business")
def churn_risk_customers(user):
    from .predictive import churn_risk

    return churn_risk(limit=20)


@tool("customer_feedback_insights", "Common service issues and dissatisfaction themes from tickets and ratings.",
      assistants=["business", "network"], permission="ai.business")
def customer_feedback_insights(user):
    from .feedback import feedback_insights

    return feedback_insights()


@tool("draft_marketing_campaign", "Create a DRAFT marketing broadcast (requires manager approval before sending).",
      {"title": {"type": "string", "required_": True}, "body": {"type": "string", "required_": True},
       "segment": {"type": "string", "enum": ["all_customers", "active", "expired", "residential", "business", "expiring_soon"]}},
      assistants=["marketing", "business"], permission="notifications.manage", kind="proposal")
def draft_marketing_campaign(user, title, body, segment="all_customers"):
    from apps.notifications.models import Broadcast

    b = Broadcast.objects.create(title=title[:200], body=body, segment=segment, channels=["in_app", "sms"], is_marketing=True,
                                 status="draft", created_by=user, ai_generated=True)
    return {"broadcast_id": b.id, "status": "draft", "message": "Draft saved. It must be approved before it is sent.",
            "linked_object": f"notifications.Broadcast:{b.pk}"}


# ------------------------------------------------------------------ technician tools
@tool("my_work_orders", "List the technician's assigned jobs.", assistants=["technician"], permission="fieldops.view")
def my_work_orders(user):
    from apps.support.models import WorkOrder

    qs = WorkOrder.objects.filter(technician=user).exclude(status__in=["completed", "cancelled"])
    return {"jobs": list(qs.values("id", "number", "work_type", "title", "status", "scheduled_start")[:20])}


@tool("router_health", "Health of a specific router (CPU, memory, sessions, alerts).", {"router_id": {"type": "integer", "required_": True}},
      assistants=["technician", "network"], permission="network.view")
def router_health(user, router_id):
    from apps.network.models import NetworkAlert, Router

    r = Router.objects.get(pk=router_id)
    return {"name": r.name, "status": r.status, "cpu": r.cpu_load, "memory": r.memory_used_percent, "sessions": r.active_sessions,
            "last_seen": r.last_seen_at, "open_alerts": list(NetworkAlert.objects.filter(router=r, resolved_at__isnull=True)
                                                              .values("kind", "message")[:10])}
