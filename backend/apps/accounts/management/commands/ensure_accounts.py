"""Create or update real (non-demo) accounts for every portal from one environment variable.

    NETPILOT_ACCOUNTS='[{"email": "...", "role": "network_admin", "password": "...", "name": "First Last",
                         "phone": "0712345678", "organisation": "Acme Ltd"}, ...]'

Each role also gets the record its portal needs, so the account works immediately:
  staff roles        → EmployeeProfile (department)        customers        → Customer account
  business_customer  → Customer + BusinessAccount           business_partner → Partner (active)
  marketplace_vendor → Vendor (verified)                    academy_instructor → InstructorProfile (approved)

Idempotent (safe on every start; used by deploy/render/start.sh because the free plan's database resets).
Passwords are never printed; weak passwords (< 10 chars) are rejected.
"""
import json
import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.accounts.rbac import ROLE_CHOICES
from apps.core.audit import audit

STAFF_DEPARTMENTS = {
    "super_admin": "Management", "isp_owner": "Management", "operations_manager": "Operations",
    "network_admin": "Network Operations", "finance_manager": "Finance", "support_agent": "Customer Support",
    "field_technician": "Field Operations", "sales_agent": "Sales",
}


class Command(BaseCommand):
    help = "Create/update real portal accounts from the NETPILOT_ACCOUNTS environment variable (JSON list)."

    def handle(self, *args, **opts):
        raw = os.environ.get("NETPILOT_ACCOUNTS", "").strip()
        if not raw:
            self.stdout.write("NETPILOT_ACCOUNTS not set; no portal accounts to ensure.")
            return
        try:
            entries = json.loads(raw)
            assert isinstance(entries, list)
        except (ValueError, AssertionError):
            self.stderr.write("NETPILOT_ACCOUNTS must be a JSON list of objects; nothing created.")
            return
        roles = {r for r, _ in ROLE_CHOICES}
        for e in entries:
            email, role, pw = str(e.get("email", "")).strip().lower(), e.get("role", ""), str(e.get("password", ""))
            if not email or role not in roles or len(pw) < 10:
                self.stderr.write(f"Skipping entry for {email or '?'}: needs email, a valid role and a 10+ character password.")
                continue
            try:
                created = self.ensure(email, role, pw, e)
                self.stdout.write(self.style.SUCCESS(f"Account {'created' if created else 'verified'}: {email} ({role})"))
            except Exception as exc:  # one bad entry must not block the others or the server start
                self.stderr.write(f"Could not ensure {email}: {exc}")

    @transaction.atomic
    def ensure(self, email, role, pw, e):
        User = get_user_model()
        first, _, last = str(e.get("name") or role.replace("_", " ").title()).partition(" ")
        user = User.objects.filter(email=email).first()
        created = user is None
        if created:
            user = User.objects.create_user(email=email, password=pw, role=role, first_name=first, last_name=last,
                                            phone=e.get("phone", ""), privacy_consent_at=timezone.now(),
                                            phone_verified=bool(e.get("phone")))
        else:
            user.role, user.is_active = role, True
            if not user.check_password(pw):
                user.set_password(pw)
        user.is_staff = role in STAFF_DEPARTMENTS
        user.is_superuser = role == "super_admin"
        user.save()
        self.link_profile(user, role, e)
        if created:
            audit("account.bootstrapped", category="security", target=user, metadata={"role": role, "source": "environment"})
        return created

    def link_profile(self, user, role, e):
        org = e.get("organisation") or f"{user.first_name} {user.last_name}".strip() or user.email
        phone = user.phone or ""
        if role in STAFF_DEPARTMENTS:
            from apps.accounts.models import Department, EmployeeProfile

            dept, _ = Department.objects.get_or_create(name=STAFF_DEPARTMENTS[role])
            EmployeeProfile.objects.get_or_create(user=user, defaults={
                "employee_number": f"NP{user.pk:05d}", "department": dept, "job_title": dict(ROLE_CHOICES)[role], "is_on_duty": True})
        elif role in ("residential_customer", "business_customer", "institutional_customer"):
            from apps.customers.services import create_customer_for_user

            ctype = {"residential_customer": "residential", "business_customer": "business", "institutional_customer": "institutional"}[role]
            customer = getattr(user, "customer", None) or create_customer_for_user(
                user, ctype, **({"business_name": org} if ctype != "residential" else {}))
            if role == "business_customer":
                from apps.business.models import BusinessAccount

                BusinessAccount.objects.get_or_create(customer=customer, defaults={"company_name": org, "support_tier": "priority"})
        elif role == "business_partner":
            from apps.partners.models import Partner

            Partner.objects.get_or_create(user=user, defaults={
                "partner_type": e.get("partner_type", "reseller"), "business_name": org, "contact_name": org,
                "phone": phone, "email": user.email, "status": "active"})
        elif role == "marketplace_vendor":
            from apps.market.models import Vendor

            Vendor.objects.get_or_create(user=user, defaults={
                "business_name": org, "slug": slugify(org)[:40] + f"-{user.pk}", "phone": phone, "email": user.email,
                "status": "verified", "terms_accepted_at": timezone.now()})
        elif role == "academy_instructor":
            from apps.academy.models import InstructorProfile

            InstructorProfile.objects.get_or_create(user=user, defaults={"status": "approved", "content_rights_confirmed": True,
                                                                         "bio": e.get("bio", ""), "expertise": e.get("expertise", []), "payout_phone": phone})
