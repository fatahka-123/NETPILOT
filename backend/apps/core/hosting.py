"""Keep chosen settings in the host's environment so they survive restarts on hosts that reset the database.

On Render, set RENDER_API_KEY (a key from Account settings → API keys) on the service. Render provides
RENDER_SERVICE_ID itself. Values are written with Render's "Add or update environment variable" API and take
effect the next time the service starts; until then the database copy is already in use.
"""
import logging
import os

import requests

log = logging.getLogger(__name__)
API = "https://api.render.com/v1"


def persistence_available() -> bool:
    return bool(os.environ.get("RENDER_API_KEY") and os.environ.get("RENDER_SERVICE_ID"))


def persist_env(values: dict) -> dict:
    """Write {NAME: value} to the host environment. Empty values are skipped. Returns {"ok", "saved", "failed"}."""
    if not persistence_available():
        return {"ok": False, "available": False, "saved": [], "failed": []}
    key, service = os.environ["RENDER_API_KEY"], os.environ["RENDER_SERVICE_ID"]
    saved, failed = [], []
    for name, value in values.items():
        if value in (None, ""):
            continue
        try:
            r = requests.put(f"{API}/services/{service}/env-vars/{name}", json={"value": str(value)}, timeout=10,
                             headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
            (saved if r.status_code < 300 else failed).append(name)
            if r.status_code >= 300:
                log.warning("Render env update %s failed: %s", name, r.status_code)
        except requests.RequestException as exc:
            failed.append(name)
            log.warning("Render env update %s failed: %s", name, exc)
    return {"ok": not failed, "available": True, "saved": saved, "failed": failed}
