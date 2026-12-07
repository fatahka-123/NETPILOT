"""Keep secrets out of the server log.

Safaricom's confirmation address carries a secret code (/pay/notify/<kind>/<code>/). The web server's access log
writes every address it serves, so the code is replaced with ••• before the line is written."""
import logging
import re

_SECRET_PATH = re.compile(r"(/notify/[a-z0-9_-]+/)[^/\s\"]+")


def redact(text):
    return _SECRET_PATH.sub(r"\1•••", text) if isinstance(text, str) else text


class RedactSecretPaths(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) for a in record.args)
        elif isinstance(record.msg, str):
            record.msg = redact(record.msg)
        return True


def install():
    f = RedactSecretPaths()
    for name in ("uvicorn.access", "uvicorn.error", "django.request", "django.server"):
        lg = logging.getLogger(name)
        if not any(isinstance(x, RedactSecretPaths) for x in lg.filters):
            lg.addFilter(f)
