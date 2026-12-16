"""JWT authentication for WebSocket connections.

The browser sends its access token as the second WebSocket subprotocol (["netpilot.jwt", <token>]), so it never
appears in the connection address and therefore never in server logs. ?token=<access> still works for older
app versions still open in someone's browser."""
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser


SUBPROTOCOL = "netpilot.jwt"


@database_sync_to_async
def _user_from_token(token):
    from apps.accounts.authentication import NetPilotJWTAuthentication as JWTAuthentication

    from apps.accounts.services import mfa_setup_required

    try:
        auth = JWTAuthentication()
        user = auth.get_user(auth.get_validated_token(token))
    except Exception:
        return AnonymousUser()
    return AnonymousUser() if mfa_setup_required(user) else user  # staff must turn on 2-step sign-in first


class JWTAuthMiddleware:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        protocols = scope.get("subprotocols") or []
        if len(protocols) >= 2 and protocols[0] == SUBPROTOCOL:
            token = protocols[1]
        else:
            token = parse_qs(scope.get("query_string", b"").decode()).get("token", [None])[0]
        scope["user"] = await _user_from_token(token) if token else AnonymousUser()
        return await self.inner(scope, receive, send)
