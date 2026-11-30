import logging

from rest_framework.views import exception_handler

logger = logging.getLogger("netpilot")


class IntegrationError(Exception):
    """Raised when an external integration (router, M-Pesa, SMS…) fails."""

    def __init__(self, message, *, kind="", retryable=True, ambiguous=False):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable
        # True when the request may have been accepted even though we got no answer (e.g. a timeout): the caller must
        # not treat it as failed, and must never resend it automatically.
        self.ambiguous = ambiguous


def netpilot_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        if isinstance(exc, IntegrationError):
            from rest_framework.response import Response

            logger.warning("integration error kind=%s: %s", exc.kind, exc)
            return Response({"error": "integration_error", "kind": exc.kind, "detail": str(exc)}, status=502)
        return None
    if isinstance(response.data, dict) and "detail" in response.data:
        response.data = {"error": getattr(exc, "default_code", "error"), "detail": response.data["detail"]}
    return response
