from rest_framework.exceptions import AuthenticationFailed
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
