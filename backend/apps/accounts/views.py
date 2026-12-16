from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import decorators, permissions, response, status, throttling, views, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.api import HasCode, NetPilotViewSet
from apps.core.audit import audit
from apps.core.middleware import client_ip

from . import services
from .models import Department, EmployeeProfile, LoginEvent, Role, Shift, StaffActivity, User, UserSession
from .rbac import PERMISSIONS, ROLE_CHOICES, STAFF_ROLES
from .serializers import (ChangePasswordSerializer, DepartmentSerializer, EmployeeProfileSerializer,
                          LoginEventSerializer, LoginSerializer, PasswordResetConfirmSerializer,
                          PasswordResetRequestSerializer, RegisterSerializer, RoleSerializer, ShiftSerializer,
                          StaffActivitySerializer, StaffUserSerializer, UserSerializer, UserSessionSerializer)
from .validators import normalize_ke_phone


class AuthThrottle(throttling.AnonRateThrottle):
    scope = "auth"


def issue_tokens(user, request):
    refresh = RefreshToken.for_user(user)
    refresh["role"] = user.role
    UserSession.objects.create(user=user, jti=refresh["jti"], ip_address=client_ip(request),
                               user_agent=request.META.get("HTTP_USER_AGENT", "")[:255])
    return {"access": str(refresh.access_token), "refresh": str(refresh), "user": UserSerializer(user).data}


class RegisterView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [AuthThrottle]

    @transaction.atomic
    def post(self, request):
        s = RegisterSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        role = {"residential": "residential_customer", "business": "business_customer",
                "institutional": "institutional_customer"}[d["customer_type"]]
        user = User.objects.create_user(
            email=d["email"], password=d["password"], phone=d["phone"], first_name=d["first_name"],
            last_name=d["last_name"], role=role, language=d["language"], marketing_consent=d["marketing_consent"],
            privacy_consent_at=timezone.now(),
        )
        from apps.customers.services import create_customer_for_user

        customer = create_customer_for_user(user, d["customer_type"])
        if d.get("referral_code"):
            from apps.rewards.services import record_referral_signup

            record_referral_signup(d["referral_code"], customer)
        code = services.issue_otp(user.phone, "phone_verify", user)
        from apps.notifications.services import notify

        notify(user, "registration", {"name": user.first_name, "account_number": customer.account_number, "otp": code},
               channels=["sms", "email", "in_app"])
        audit("auth.register", category="auth", target=user, actor=user)
        return response.Response(issue_tokens(user, request), status=status.HTTP_201_CREATED)


class LoginView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [AuthThrottle]

    def post(self, request):
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        email = s.validated_data["email"].lower()
        user = User.objects.filter(email__iexact=email).first()
        from apps.core.live import demo_accounts_off, is_demo_email

        if user and demo_accounts_off() and is_demo_email(user.email):
            user = None  # demo accounts share one password: never accepted on the real server
        generic = {"error": "invalid_credentials", "detail": "Invalid email or password."}
        if not user or not user.is_active:
            services.record_login(None, "login_failed", request, email)
            return response.Response(generic, status=401)
        if user.is_locked:
            services.record_login(user, "login_locked", request, email)
            return response.Response({"error": "locked", "detail": "Too many attempts. Try again later."}, status=423)
        if not user.check_password(s.validated_data["password"]):
            services.register_failure(user)
            services.record_login(user, "login_failed", request, email)
            return response.Response(generic, status=401)
        if user.mfa_enabled:
            code = s.validated_data.get("mfa_code")
            if not code:
                return response.Response({"error": "mfa_required", "detail": "Enter your authenticator code."}, status=401)
            if not services.verify_totp(user, code):
                services.record_login(user, "mfa_failed", request, email)
                return response.Response({"error": "mfa_invalid", "detail": "Invalid authenticator code."}, status=401)
        user.failed_logins = 0
        user.save(update_fields=["failed_logins"])
        services.alert_if_new_place(user, request)
        services.record_login(user, "login_success", request, email)
        if user.is_staff_member:
            audit("auth.staff_login", category="auth", target=user, actor=user)
        tokens = issue_tokens(user, request)
        if services.mfa_setup_required(user):
            tokens["mfa_setup_required"] = True  # the app sends them to /setup-2fa before anything else
        return response.Response(tokens)


class RefreshView(views.APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        from rest_framework_simplejwt.exceptions import TokenError

        try:
            old = RefreshToken(request.data.get("refresh", ""))
        except TokenError:
            return response.Response({"error": "invalid_token", "detail": "Session expired."}, status=401)
        session = UserSession.objects.filter(jti=old["jti"], revoked_at__isnull=True).first()
        if not session:
            return response.Response({"error": "revoked", "detail": "Session revoked."}, status=401)
        from .authentication import issued_before_account

        user = User.objects.filter(pk=old.get("user_id")).first()
        if not user or issued_before_account(old, user):
            return response.Response({"error": "invalid_token", "detail": "Session expired."}, status=401)
        if not user.is_active:
            return response.Response({"error": "inactive"}, status=401)
        old.blacklist()
        new = RefreshToken.for_user(user)
        session.jti = new["jti"]
        session.save()
        return response.Response({"access": str(new.access_token), "refresh": str(new)})


class LogoutView(views.APIView):
    def post(self, request):
        try:
            token = RefreshToken(request.data.get("refresh", ""))
            UserSession.objects.filter(jti=token["jti"]).update(revoked_at=timezone.now())
            token.blacklist()
        except Exception:
            pass
        services.record_login(request.user, "logout", request)
        return response.Response(status=204)


class MeView(views.APIView):
    def get(self, request):
        return response.Response(UserSerializer(request.user).data)

    def patch(self, request):
        s = UserSerializer(request.user, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return response.Response(s.data)


class ChangePasswordView(views.APIView):
    def post(self, request):
        s = ChangePasswordSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if not request.user.check_password(s.validated_data["current_password"]):
            raise ValidationError({"current_password": "Incorrect password."})
        from django.contrib.auth.password_validation import validate_password

        validate_password(s.validated_data["new_password"], request.user)
        request.user.set_password(s.validated_data["new_password"])
        request.user.save()
        UserSession.objects.filter(user=request.user, revoked_at__isnull=True).update(revoked_at=timezone.now())
        audit("auth.password_change", category="auth", target=request.user)
        return response.Response({"detail": "Password changed. Other sessions were signed out."})


class PasswordResetRequestView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [AuthThrottle]

    def post(self, request):
        s = PasswordResetRequestSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        ident = s.validated_data["identifier"].strip()
        user = User.objects.filter(Q(email__iexact=ident) | Q(phone=normalize_ke_phone(ident))).first()
        if user and user.is_active:
            dest = user.phone or user.email
            code = services.issue_otp(dest, "password_reset", user)
            from apps.notifications.services import notify

            notify(user, "password_reset", {"otp": code}, channels=["sms", "email"])
            services.record_login(user, "password_reset_requested", request)
        # Same response whether or not the account exists (prevents account enumeration).
        return response.Response({"detail": "If the account exists, a reset code has been sent."})


class PasswordResetConfirmView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [AuthThrottle]

    def post(self, request):
        s = PasswordResetConfirmSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        ident = s.validated_data["identifier"].strip()
        user = User.objects.filter(Q(email__iexact=ident) | Q(phone=normalize_ke_phone(ident))).first()
        if not user or not services.verify_otp(user.phone or user.email, "password_reset", s.validated_data["code"]):
            raise ValidationError({"code": "Invalid or expired code."})
        from django.contrib.auth.password_validation import validate_password

        validate_password(s.validated_data["new_password"], user)
        user.set_password(s.validated_data["new_password"])
        user.locked_until = None
        user.save()
        UserSession.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())
        audit("auth.password_reset", category="auth", target=user, actor=user)
        return response.Response({"detail": "Password updated. Please sign in."})


class VerifyPhoneView(views.APIView):
    def post(self, request):
        if services.verify_otp(request.user.phone, "phone_verify", str(request.data.get("code", ""))):
            request.user.phone_verified = True
            request.user.save(update_fields=["phone_verified"])
            return response.Response({"detail": "Phone verified."})
        raise ValidationError({"code": "Invalid or expired code."})

    def put(self, request):  # resend
        code = services.issue_otp(request.user.phone, "phone_verify", request.user)
        from apps.notifications.services import notify

        notify(request.user, "account_verification", {"otp": code}, channels=["sms"])
        return response.Response({"detail": "Code sent."})


class MFAView(views.APIView):
    """GET: start setup (returns otpauth URI). POST {code}: confirm & enable. DELETE {code}: disable."""

    def get(self, request):
        u = request.user
        if not u.mfa_secret or not u.mfa_enabled:
            u.mfa_secret = services.new_mfa_secret()
            u.save(update_fields=["mfa_secret"])
        return response.Response({"otpauth_uri": services.mfa_uri(u), "enabled": u.mfa_enabled})

    def post(self, request):
        if not services.verify_totp(request.user, request.data.get("code", "")):
            raise ValidationError({"code": "Invalid code."})
        request.user.mfa_enabled = True
        request.user.save(update_fields=["mfa_enabled"])
        audit("auth.mfa_enabled", category="auth", target=request.user)
        return response.Response({"enabled": True})

    def delete(self, request):
        if not services.verify_totp(request.user, request.data.get("code", "")):
            raise ValidationError({"code": "Invalid code."})
        request.user.mfa_enabled = False
        request.user.mfa_secret = ""
        request.user.save(update_fields=["mfa_enabled", "mfa_secret"])
        audit("auth.mfa_disabled", category="auth", target=request.user)
        return response.Response({"enabled": False})


class SessionViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = UserSessionSerializer

    def get_queryset(self):
        return UserSession.objects.filter(user=self.request.user, revoked_at__isnull=True)

    @decorators.action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        s = self.get_object()
        s.revoked_at = timezone.now()
        s.save()
        return response.Response(status=204)


class SecurityHistoryViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = LoginEventSerializer

    def get_queryset(self):
        return LoginEvent.objects.filter(user=self.request.user)[:100]


class UserAdminViewSet(NetPilotViewSet):
    """Staff/employee account management. Role changes require permissions.manage."""

    queryset = User.objects.all()
    serializer_class = StaffUserSerializer
    module = "staff"
    audit_category = "permission"
    filterset_fields = ["role", "is_active"]
    search_fields = ["email", "first_name", "last_name", "phone"]

    def staff_queryset(self, qs, user):
        # Only people who can manage permissions see every account; others see staff only.
        if self.request.query_params.get("staff") == "1":
            return qs.filter(role__in=STAFF_ROLES)
        return qs if user.has_code("permissions.manage") else qs.filter(role__in=STAFF_ROLES)

    PROTECTED_ROLES = ("super_admin", "isp_owner")
    POWERFUL_CODES = ("*", "permissions.manage", "finance.adjust", "staff.manage")

    def _is_owner(self):
        return self.request.user.role in self.PROTECTED_ROLES

    def _refuse(self, target, attempt, message):
        audit("staff.blocked", category="permission", target=target, metadata={"attempt": attempt})
        raise PermissionDenied(message)

    def _guard_role_change(self, serializer):
        new_role = serializer.validated_data.get("role")
        extra = serializer.validated_data.get("extra_permissions")
        target = serializer.instance
        changing = (new_role and (not target or new_role != target.role)) or extra is not None
        if changing and not self.request.user.has_code("permissions.manage"):
            raise PermissionDenied("Changing roles or permissions requires permissions.manage")
        if new_role in self.PROTECTED_ROLES and not self._is_owner():
            self._refuse(target or self.request.user, f"grant the {new_role} role", "Only an owner or super administrator can grant that role.")
        if extra and any(p in self.POWERFUL_CODES or p.endswith(".*") for p in extra) and not self._is_owner():
            self._refuse(target or self.request.user, "grant powerful extra permissions",
                         "Only an owner or super administrator can grant these permissions.")
        if target is not None:
            # Owner and super-admin accounts can only be changed by an owner or super admin — otherwise a manager could
            # reset the owner's password or email and take the whole system over.
            if target.role in self.PROTECTED_ROLES and not self._is_owner():
                self._refuse(target, "change an owner account", "Only an owner or super administrator can change this account.")
            if target.pk == self.request.user.pk and (changing or serializer.validated_data.get("is_active") is False):
                self._refuse(target, "change their own role or permissions",
                             "You can't change your own role, permissions or status. Ask another administrator.")

    def perform_create(self, serializer):
        self._guard_role_change(serializer)
        user = serializer.save()
        audit("staff.create", category="permission", target=user, changes={"role": user.role})

    def perform_update(self, serializer):
        self._guard_role_change(serializer)
        inst = serializer.instance
        before = {"role": inst.role, "is_active": inst.is_active}
        old_email = inst.email
        pw_changed = bool(serializer.validated_data.get("password")) and inst.pk != self.request.user.pk
        extra = serializer.validated_data.get("extra_permissions")
        user = serializer.save()
        changes = {"before": before, "after": {"role": user.role, "is_active": user.is_active}}
        if pw_changed:
            changes["password_changed"] = True
        if user.email != old_email:
            changes["email_changed"] = True
        if extra is not None:
            changes["extra_permissions"] = list(extra)
        audit("staff.update", category="permission", target=user, changes=changes)

    AREA_LABELS = [  # permission prefix -> plain area name shown as a chip
        ("dashboard", "Dashboard"), ("customers", "Users"), ("subscriptions", "Activation"), ("network", "Routers"),
        ("hotspot", "Vouchers & hotspot"), ("catalog", "Packages"), ("notifications", "SMS"), ("support", "Tickets"),
        ("fieldops", "Field jobs"), ("payments", "Payments"), ("finance", "Finance"), ("expenses", "Expenses"),
        ("reports", "Reports"), ("staff", "Staff"), ("audit", "Audit log"), ("coverage", "Coverage"), ("sales", "Sales"),
        ("partners", "Partners"), ("quality", "Network quality"), ("ai", "AI assistant"),
    ]

    @decorators.action(detail=False, methods=["get"], url_path="role-catalog")
    def role_catalog(self, request):
        """Staff roles with the areas each can open, for the Staff & roles page. Owner-level roles are listed as
        protected and can't be handed out from there."""
        self.require("staff.view")
        rows = []
        for code, label in ROLE_CHOICES:
            if code not in STAFF_ROLES:
                continue
            perms = Role.permissions_for(code)
            if "*" in perms:
                areas = ["Everything"]
            else:
                areas = [lbl for pre, lbl in self.AREA_LABELS if any(p.split(".")[0] == pre for p in perms)]
            powerful = "*" in perms or any(p in self.POWERFUL_CODES for p in perms)
            rows.append({"code": code, "label": label, "areas": areas, "protected": code in self.PROTECTED_ROLES,
                         "assignable": code not in self.PROTECTED_ROLES and (not powerful or self._is_owner()),
                         "members": User.objects.filter(role=code, is_active=True).count()})
        return response.Response(rows)

    def perform_destroy(self, instance):
        if instance.role in self.PROTECTED_ROLES and not self._is_owner():
            self._refuse(instance, "deactivate an owner account", "Only an owner or super administrator can deactivate this account.")
        if instance.pk == self.request.user.pk:
            raise PermissionDenied("You can't deactivate your own account.")
        instance.is_active = False  # never hard-delete accounts; keeps audit integrity
        instance.save()
        audit("staff.deactivate", category="permission", target=instance)


class RoleViewSet(NetPilotViewSet):
    queryset = Role.objects.all()
    serializer_class = RoleSerializer
    module = "permissions"
    view_code = "staff.view"
    manage_code = "permissions.manage"
    http_method_names = ["get", "patch", "head", "options"]
    audit_category = "permission"

    def perform_update(self, serializer):
        if self.request.user.role not in ("super_admin", "isp_owner"):
            audit("staff.blocked", category="permission", target=serializer.instance, metadata={"attempt": "change role permissions"})
            raise PermissionDenied("Only an owner or super administrator can change what a role is allowed to do.")
        if serializer.instance.code in ("super_admin", "isp_owner"):
            raise PermissionDenied("The owner and super administrator roles always have full access.")
        super().perform_update(serializer)

    @decorators.action(detail=False, methods=["get"])
    def matrix(self, request):
        roles = {r.code: r.permissions for r in Role.objects.all()}
        from .rbac import DEFAULT_ROLE_PERMISSIONS, matches

        out = []
        for code, label in ROLE_CHOICES:
            granted = roles.get(code, DEFAULT_ROLE_PERMISSIONS.get(code, []))
            out.append({"role": code, "label": label, "permissions": {p: matches(granted, p) for p in PERMISSIONS}})
        return response.Response({"permissions": PERMISSIONS, "roles": out})


class EmployeeViewSet(NetPilotViewSet):
    queryset = EmployeeProfile.objects.select_related("user", "department")
    serializer_class = EmployeeProfileSerializer
    module = "staff"
    filterset_fields = ["department", "is_on_duty"]
    search_fields = ["employee_number", "user__first_name", "user__last_name"]

    @decorators.action(detail=True, methods=["get"])
    def performance(self, request, pk=None):
        from apps.support.analytics import staff_performance

        return response.Response(staff_performance(self.get_object().user))


class DepartmentViewSet(NetPilotViewSet):
    queryset = Department.objects.all()
    serializer_class = DepartmentSerializer
    module = "staff"


class ShiftViewSet(NetPilotViewSet):
    queryset = Shift.objects.select_related("employee__user")
    serializer_class = ShiftSerializer
    module = "staff"
    owner_field = "employee__user"
    filterset_fields = ["employee"]


class StaffActivityViewSet(NetPilotViewSet):
    queryset = StaffActivity.objects.select_related("employee__user")
    serializer_class = StaffActivitySerializer
    module = "staff"
    http_method_names = ["get"]
    filterset_fields = ["employee"]


class LoginEventAdminViewSet(NetPilotViewSet):
    queryset = LoginEvent.objects.select_related("user")
    serializer_class = LoginEventSerializer
    module = "audit"
    http_method_names = ["get"]
    filterset_fields = ["event", "user"]
