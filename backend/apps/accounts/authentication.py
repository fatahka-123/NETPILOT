from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework_simplejwt.authentication import JWTAuthentication


def issued_before_account(token, user) -> bool:
    """A token signed before this account existed belongs to an earlier account (e.g. after a data reset)."""
    iat = token.get("iat")
    return bool(iat and user.date_joined and iat < user.date_joined.timestamp() - 5)


class NetPilotJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if issued_before_account(validated_token, user):
            raise AuthenticationFailed("Your session has ended. Please sign in again.", code="session_expired")
        return user


class MFASetupRequired(PermissionDenied):
    default_code = "mfa_setup_required"
    default_detail = "Turn on 2-step sign-in to continue: open Set up 2-step sign-in."


# What a staff member can still reach before turning on 2-step sign-in: their own details, the setup itself, sign out.
MFA_SETUP_ALLOWED = ("/api/v1/accounts/me/", "/api/v1/accounts/mfa/", "/api/v1/accounts/logout/")


def _internal(request):
    """The server's own warm-up (straight to the app on this machine, not through the public web server)."""
    return request.META.get("REMOTE_ADDR") in ("127.0.0.1", "::1") and not request.META.get("HTTP_X_FORWARDED_FOR")


class StaffMFAJWTAuthentication(NetPilotJWTAuthentication):
    """Staff who haven't turned on 2-step sign-in can only set it up (when REQUIRE_STAFF_MFA is on)."""

    def authenticate(self, request):
        result = super().authenticate(request)
        if result:
            from .services import mfa_setup_required

            if mfa_setup_required(result[0]) and not request.path.startswith(MFA_SETUP_ALLOWED) and not _internal(request):
                raise MFASetupRequired()
        return result
