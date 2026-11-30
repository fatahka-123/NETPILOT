from django.urls import path

from .consumers import NOCConsumer, UserConsumer

websocket_urlpatterns = [
    path("ws/noc/", NOCConsumer.as_asgi()),
    path("ws/me/", UserConsumer.as_asgi()),
]
