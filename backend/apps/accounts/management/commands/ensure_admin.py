"""Create or update the platform owner account from environment variables.

    NETPILOT_ADMIN_EMAIL, NETPILOT_ADMIN_PASSWORD, NETPILOT_ADMIN_NAME (optional "First Last")

Idempotent: safe to run on every start (used by deploy/render/start.sh so the account survives
ephemeral databases). Does nothing when the variables are not set. The password is never printed.
"""
import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.core.audit import audit


class Command(BaseCommand):
    help = "Create/update the owner (super admin) account from NETPILOT_ADMIN_* environment variables."

    def handle(self, *args, **opts):
        email = os.environ.get("NETPILOT_ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("NETPILOT_ADMIN_PASSWORD", "")
        if not email or not password:
            self.stdout.write("NETPILOT_ADMIN_EMAIL/PASSWORD not set; skipping owner account.")
            return
        if len(password) < 10:
            self.stderr.write("NETPILOT_ADMIN_PASSWORD must be at least 10 characters; owner account not created.")
            return
        first, _, last = os.environ.get("NETPILOT_ADMIN_NAME", "NetPilot Owner").partition(" ")
        User = get_user_model()
        user = User.objects.filter(email=email).first()
        created = user is None
        if created:
            user = User.objects.create_superuser(email=email, password=password, first_name=first, last_name=last)
        else:
            user.role, user.is_staff, user.is_superuser, user.is_active = "super_admin", True, True, True
            if not user.check_password(password):
                user.set_password(password)
            if os.environ.get("NETPILOT_ADMIN_RESET_2FA", "").lower() == "true" and user.mfa_enabled:
                # Lost phone: set NETPILOT_ADMIN_RESET_2FA=true on Render, restart, set up 2-step sign-in again,
                # then delete the setting.
                user.mfa_enabled, user.mfa_secret = False, ""
                audit("auth.mfa_reset", category="security", target=user, metadata={"source": "NETPILOT_ADMIN_RESET_2FA"})
                self.stdout.write(self.style.WARNING("Owner 2-step sign-in was reset (NETPILOT_ADMIN_RESET_2FA). Remove that setting."))
            user.save()
        if created:
            audit("account.owner_bootstrapped", category="security", target=user, metadata={"source": "environment"})
        self.stdout.write(self.style.SUCCESS(f"Owner account {'created' if created else 'verified'}: {email}"))
