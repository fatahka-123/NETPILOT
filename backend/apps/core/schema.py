from drf_spectacular.openapi import AutoSchema
from drf_spectacular.types import OpenApiTypes


class NetPilotAutoSchema(AutoSchema):
    """Documents plain APIViews (no serializer_class) as generic JSON objects instead of skipping them."""

    def _get_serializer(self):
        if not hasattr(self.view, "get_serializer") and not getattr(self.view, "serializer_class", None):
            return None
        return super()._get_serializer()

    def get_request_serializer(self):
        s = super().get_request_serializer()
        if s is None and self.method in ("POST", "PUT", "PATCH"):
            return OpenApiTypes.OBJECT
        return s

    def get_response_serializers(self):
        s = super().get_response_serializers()
        return OpenApiTypes.OBJECT if s is None else s
