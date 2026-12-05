"""Communications oversight: every message, enquiry and request in NetPilot in one list for the owner.

Sources: support tickets, WhatsApp chats handed to a person, live chats, website/contact enquiries (leads),
installation requests, business service requests, privacy requests, community feedback and messages that couldn't be
delivered. For each item NetPilot works out whether a customer is waiting on staff, for how long, whether any staff
member has picked it up, and whether it's past its response target. The owner can reply, assign it to someone or mark
it handled from the same place; every action is recorded in the audit trail.
"""
from datetime import timedelta

from django.db.models import Max, Q
from django.utils import timezone

from .audit import audit
from .models import InboxState

# How long a customer may wait for a person before an item counts as overdue (minutes).
TARGET = {"ticket": {"urgent": 15, "high": 30, "normal": 60, "low": 240}, "whatsapp": 10, "chat": 5, "lead": 120,
          "installation": 2880, "business": 1440, "privacy": 1440, "feedback": 2880, "undelivered": 30}
KIND_LABEL = {"ticket": "Support ticket", "whatsapp": "WhatsApp", "chat": "Live chat", "lead": "Enquiry",
              "installation": "Installation request", "business": "Business request", "privacy": "Privacy request",
              "feedback": "Community feedback", "undelivered": "Undelivered message"}


def _staff_q(prefix="author__"):
    from apps.accounts.rbac import STAFF_ROLES

    return Q(**{f"{prefix}role__in": list(STAFF_ROLES)})


def _name(user):
    return (user.get_full_name() or user.email) if user else ""


def collect(limit=400):
    """All open items, newest problems first. Each item is a plain dict the API returns as-is."""
    from apps.business.models import BusinessServiceRequest
    from apps.community.models import CommunityFeedback
    from apps.core.models import PrivacyRequest
    from apps.coverage.models import Lead
    from apps.notifications.models import NotificationDelivery, WhatsAppConversation
    from apps.support.models import ChatSession, InstallationRequest, Ticket

    now = timezone.now()
    items = []

    def add(kind, obj_id, *, title, preview, who, contact, since, status, assigned=None, seen, link, target,
            can_reply=False, waiting=True, ref=""):
        items.append({"key": f"{kind}:{obj_id}", "kind": kind, "kind_label": KIND_LABEL[kind], "id": obj_id, "ref": ref,
                      "title": title[:160], "preview": (preview or "")[:280], "from_name": who, "from_contact": contact,
                      "waiting_since": since, "status": status, "assigned_to": _name(assigned),
                      "assigned_to_id": assigned.pk if assigned else None, "seen_by_staff": bool(seen),
                      "waiting_on_staff": waiting, "target_minutes": target, "link": link, "can_reply": can_reply})

    # 1. Support tickets
    tickets = (Ticket.objects.exclude(status__in=("resolved", "closed")).select_related("customer__user", "assigned_to")
               .annotate(last_staff=Max("messages__created_at", filter=_staff_q("messages__author__") & Q(messages__is_internal=False)),
                         last_cust=Max("messages__created_at", filter=~_staff_q("messages__author__")))
               .order_by("-updated_at")[:limit])
    for t in tickets:
        since = max(x for x in (t.created_at, t.last_cust) if x)
        waiting = t.status != "awaiting_customer" and (t.last_staff is None or since > t.last_staff)
        last = t.messages.order_by("-created_at").first()
        u = t.customer.user if t.customer else None
        add("ticket", t.pk, ref=t.number, title=f"{t.number} · {t.subject}", preview=last.body if last else t.description,
            who=_name(u) or "Customer", contact=(u.phone or u.email) if u else "", since=since, status=t.get_status_display(),
            assigned=t.assigned_to, seen=t.assigned_to_id or t.first_response_at, link=f"/support-desk?ticket={t.pk}",
            target=TARGET["ticket"].get(t.priority, 60), can_reply=True, waiting=waiting)

    # 2. WhatsApp chats a customer asked a person to take over
    for c in (WhatsAppConversation.objects.filter(state="handover").select_related("customer__user", "assigned_to")
              .annotate(last_human=Max("messages__created_at", filter=Q(messages__direction="out", messages__is_bot=False)))[:limit]):
        since = c.last_inbound_at or c.updated_at
        waiting = c.last_human is None or (c.last_inbound_at and c.last_inbound_at > c.last_human)
        last_in = c.messages.filter(direction="in").order_by("-created_at").first()
        add("whatsapp", c.pk, title=f"WhatsApp · {c.profile_name or c.phone}", preview=last_in.body if last_in else "",
            who=_name(c.customer.user) if c.customer else (c.profile_name or "Unknown number"), contact=c.phone, since=since,
            status="Waiting for a person" if waiting else "Answered", assigned=c.assigned_to,
            seen=c.assigned_to_id or c.last_human, link="/admin/whatsapp", target=TARGET["whatsapp"], can_reply=True,
            waiting=bool(waiting))

    # 3. Live chats
    for s in (ChatSession.objects.exclude(status="closed").select_related("customer_user", "agent")
              .annotate(last_agent=Max("messages__created_at", filter=_staff_q("messages__author__")),
                        last_cust=Max("messages__created_at", filter=~_staff_q("messages__author__")))[:limit]):
        since = max(x for x in (s.created_at, s.last_cust) if x)
        waiting = s.status == "waiting" or s.last_agent is None or since > s.last_agent
        last = s.messages.order_by("-created_at").first()
        add("chat", s.pk, title=f"Live chat · {s.topic or _name(s.customer_user)}", preview=last.body if last else s.topic,
            who=_name(s.customer_user), contact=s.customer_user.phone or s.customer_user.email, since=since,
            status=s.get_status_display(), assigned=s.agent, seen=s.agent_id, link="/support-desk/chats",
            target=TARGET["chat"], can_reply=True, waiting=waiting)

    # 4. Website, contact-form and coverage enquiries nobody has contacted yet
    for lead in Lead.objects.filter(stage="new").select_related("assigned_to").order_by("-created_at")[:limit]:
        add("lead", lead.pk, title=f"Enquiry · {lead.name} ({lead.get_source_display()})",
            preview=lead.notes or f"Interested in {lead.interest}. {lead.address}", who=lead.name,
            contact=lead.phone or lead.email, since=lead.created_at, status="Not contacted yet", assigned=lead.assigned_to,
            seen=lead.assigned_to_id, link="/admin/sales", target=TARGET["lead"], can_reply=bool(lead.phone))

    # 5. Installation requests not yet scheduled
    for r in (InstallationRequest.objects.filter(status__in=("submitted", "coverage_check", "approved"))
              .select_related("customer__user", "package").order_by("-created_at")[:limit]):
        paid = r.subscription_id and r.subscription.status == "pending_installation"
        add("installation", r.pk, ref=r.number, title=f"{r.number} · installation{' (paid)' if paid else ''}",
            preview=r.notes or (r.package.name if r.package else ""), who=_name(r.customer.user),
            contact=r.customer.user.phone or r.customer.user.email, since=r.created_at, status=r.get_status_display(),
            seen=r.approved_by_id, link="/support-desk/installations", target=TARGET["installation"] // (2 if paid else 1))

    # 6. Business service requests
    for b in BusinessServiceRequest.objects.filter(status="submitted").select_related("business", "requested_by")[:limit]:
        add("business", b.pk, title=f"Business request · {b.business}", preview=b.details,
            who=str(b.business), contact=(b.requested_by.email if b.requested_by else ""), since=b.created_at,
            status=b.get_status_display(), seen=False, link="/admin/business", target=TARGET["business"])

    # 7. Privacy requests (legal deadlines)
    for p in PrivacyRequest.objects.filter(status__in=("pending", "in_review")).select_related("user", "handled_by")[:limit]:
        add("privacy", p.pk, title=f"Privacy request · {p.get_request_type_display()}", preview=p.details, who=_name(p.user),
            contact=p.user.email, since=p.created_at, status=p.get_status_display(), assigned=p.handled_by,
            seen=p.handled_by_id, link="/admin/audit", target=TARGET["privacy"])

    # 8. Community feedback from the last two weeks
    for f in CommunityFeedback.objects.filter(created_at__gte=now - timedelta(days=14)).select_related("author")[:limit]:
        add("feedback", f.pk, title=f"Feedback · {f.topic}", preview=f.body, who=_name(f.author),
            contact=f.author.email if f.author else "", since=f.created_at, status="New", seen=False,
            link="/community", target=TARGET["feedback"])

    # 9. Messages to customers or staff that couldn't be delivered
    for d in (NotificationDelivery.objects.filter(status="failed", created_at__gte=now - timedelta(days=3))
              .exclude(channel="in_app").select_related("user").order_by("-created_at")[:100]):
        add("undelivered", d.pk, title=f"{d.get_channel_display()} not delivered · {d.subject or d.code}",
            preview=f"{d.error} — {d.body}", who=_name(d.user), contact=d.destination, since=d.created_at,
            status="Failed after 3 tries", seen=False, link="", target=TARGET["undelivered"])

    # Handled items stay hidden until something new arrives after they were handled.
    states = {s.key: s for s in InboxState.objects.filter(key__in=[i["key"] for i in items])}
    for i in items:
        st = states.get(i["key"])
        i["handled"] = bool(st and st.handled_at and st.handled_at >= i["waiting_since"])
        i["handled_by"] = _name(st.handled_by) if st and i["handled"] else ""
        i["note"] = st.note if st else ""
        mins = int((now - i["waiting_since"]).total_seconds() // 60)
        i["waiting_minutes"] = mins
        i["needs_attention"] = i["waiting_on_staff"] and not i["handled"]
        i["overdue"] = i["needs_attention"] and mins > i["target_minutes"]
        i["unseen"] = i["needs_attention"] and not i["seen_by_staff"]
    items.sort(key=lambda i: (not i["overdue"], not i["unseen"], not i["needs_attention"], -i["waiting_minutes"]))
    return items


def summary(items):
    att = [i for i in items if i["needs_attention"]]
    by_kind = {}
    for i in att:
        by_kind[i["kind_label"]] = by_kind.get(i["kind_label"], 0) + 1
    oldest = max((i["waiting_minutes"] for i in att), default=0)
    return {"needs_attention": len(att), "overdue": sum(i["overdue"] for i in att), "unseen": sum(i["unseen"] for i in att),
            "by_kind": by_kind, "oldest_waiting_minutes": oldest}


# ------------------------------------------------------------------------------------------------ actions
def act(user, key, action, body="", assignee=None):
    """reply / assign / handled / reopen on any item. Returns a short description of what happened."""
    from apps.notifications.services import notify

    kind, _, raw = key.partition(":")
    obj_id = int(raw)
    body = (body or "").strip()
    if action == "reply" and not body:
        raise ValueError("Write a message first.")
    done = ""
    if action == "reply":
        done = _reply(user, kind, obj_id, body)
    elif action == "assign":
        if assignee is None:
            raise ValueError("Choose a staff member.")
        done = _assign(user, kind, obj_id, assignee)
        notify(assignee, "generic", {"title": "Assigned to you by the owner",
                                     "body": f"{KIND_LABEL.get(kind, kind)} {key} needs your attention."}, channels=["in_app", "email"])
    elif action == "retry" and kind == "undelivered":
        from apps.notifications.models import NotificationDelivery
        from apps.notifications.services import deliver

        d = NotificationDelivery.objects.get(pk=obj_id)
        d.status, d.attempts = "queued", 0
        d = deliver(d)
        done = f"Sent again: {d.get_status_display()}."
    elif action not in ("handled", "reopen"):
        raise ValueError("Unknown action.")
    st, _ = InboxState.objects.get_or_create(key=key)
    if action in ("handled", "reply"):
        st.handled_at, st.handled_by = timezone.now(), user
    elif action == "reopen":
        st.handled_at = None
    if body and action == "handled":
        st.note = body[:2000]
    st.save()
    audit(f"inbox.{action}", category="support", metadata={"item": key, "assignee": getattr(assignee, "pk", None)})
    return done or {"handled": "Marked handled.", "reopen": "Reopened."}.get(action, "Done.")


def _reply(user, kind, obj_id, body):
    if kind == "ticket":
        from apps.support.models import Ticket
        from apps.support.services import add_message

        add_message(Ticket.objects.get(pk=obj_id), user, body)
        return "Reply sent to the customer (portal + SMS)."
    if kind == "whatsapp":
        from apps.notifications import whatsapp_bot as bot
        from apps.notifications.models import WhatsAppConversation

        conv = WhatsAppConversation.objects.get(pk=obj_id)
        if conv.assigned_to_id is None:
            conv.assigned_to = user
            conv.save(update_fields=["assigned_to", "updated_at"])
        bot.send(conv, body, author=user, is_bot=False)
        return "Reply sent on WhatsApp."
    if kind == "chat":
        from apps.support.models import ChatMessage, ChatSession

        s = ChatSession.objects.get(pk=obj_id)
        if s.agent_id is None:
            s.agent, s.status = user, "active"
            s.save(update_fields=["agent", "status", "updated_at"])
        ChatMessage.objects.create(session=s, author=user, body=body[:4000])
        return "Reply sent in the live chat."
    if kind == "lead":
        from apps.coverage.models import Lead
        from apps.notifications import providers

        lead = Lead.objects.get(pk=obj_id)
        r = providers.send_sms(lead.phone, body)
        lead.stage = "contacted"
        lead.notes = (lead.notes + f"\n[{timezone.localtime():%d %b %H:%M}] SMS from {_name(user)}: {body}").strip()[:5000]
        lead.save(update_fields=["stage", "notes", "updated_at"])
        return f"SMS sent to {lead.phone} ({r.get('status', 'sent')})."
    raise ValueError("Replies for this kind of item are made on its own page — use Open.")


def _assign(user, kind, obj_id, assignee):
    if kind == "ticket":
        from apps.support.models import Ticket

        t = Ticket.objects.get(pk=obj_id)
        t.assigned_to = assignee
        if t.status == "open":
            t.status = "assigned"
        t.save(update_fields=["assigned_to", "status", "updated_at"])
    elif kind == "whatsapp":
        from apps.notifications.models import WhatsAppConversation

        WhatsAppConversation.objects.filter(pk=obj_id).update(assigned_to=assignee, updated_at=timezone.now())
    elif kind == "chat":
        from apps.support.models import ChatSession

        ChatSession.objects.filter(pk=obj_id).update(agent=assignee, status="active", updated_at=timezone.now())
    elif kind == "lead":
        from apps.coverage.models import Lead

        Lead.objects.filter(pk=obj_id).update(assigned_to=assignee, updated_at=timezone.now())
    elif kind == "privacy":
        from apps.core.models import PrivacyRequest

        PrivacyRequest.objects.filter(pk=obj_id).update(handled_by=assignee, status="in_review", updated_at=timezone.now())
    else:
        raise ValueError("This kind of item is assigned on its own page — use Open.")
    return f"Assigned to {_name(assignee)}; they've been notified."
