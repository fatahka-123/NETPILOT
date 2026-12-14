"""Real-time channels: NOC alerts, per-user notifications, payment status."""
from asgiref.sync import async_to_sync
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.layers import get_channel_layer


class BaseConsumer(AsyncJsonWebsocketConsumer):
    required_code = None

    async def connect(self):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            await self.close(code=4401)
            return
        if self.required_code and not user.has_code(self.required_code):
            await self.close(code=4403)
            return
        self.groups_joined = self.group_names(user)
        for g in self.groups_joined:
            await self.channel_layer.group_add(g, self.channel_name)
        from .ws import SUBPROTOCOL

        # A browser that offered the token as a subprotocol needs the server to pick that protocol back.
        await self.accept(subprotocol=SUBPROTOCOL if SUBPROTOCOL in (self.scope.get("subprotocols") or []) else None)

    async def disconnect(self, code):
        for g in getattr(self, "groups_joined", []):
            await self.channel_layer.group_discard(g, self.channel_name)

    async def push(self, event):
        await self.send_json(event["payload"])


class NOCConsumer(BaseConsumer):
    required_code = "network.view"

    def group_names(self, user):
        return ["noc"]


class UserConsumer(BaseConsumer):
    def group_names(self, user):
        return [f"user-{user.pk}"]


def broadcast(group, payload):
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(group, {"type": "push", "payload": payload})
    except Exception:  # real-time push is best-effort; never break the request
        pass
