"""Smart home hub adapters. Home Assistant exposes Matter, Zigbee, Z-Wave and Wi-Fi devices through one REST API;
additional manufacturers are added by implementing another adapter with the same interface."""
import requests

from apps.core.exceptions import IntegrationError
from apps.core.integrations import logged_call

COMMANDS = {"turn_on", "turn_off", "toggle", "lock", "unlock", "set_temperature"}


class DemoAdapter:
    simulated = True

    def __init__(self, prop):
        self.prop = prop

    def command(self, device, command, params=None):
        state = dict(device.state or {})
        if command in ("turn_on", "turn_off"):
            state["on"] = command == "turn_on"
        elif command == "toggle":
            state["on"] = not state.get("on", False)
        elif command in ("lock", "unlock"):
            state["locked"] = command == "lock"
        elif command == "set_temperature":
            state["target_c"] = (params or {}).get("temperature")
        state.update({k: v for k, v in (params or {}).items() if k in ("brightness", "color")})
        return {"state": state, "simulated": True}

    def refresh(self, device):
        return {"state": device.state, "online": True, "simulated": True}


class HomeAssistantAdapter:
    simulated = False

    def __init__(self, prop):
        if not prop.hub_url or not prop._hub_token:
            raise IntegrationError("Home Assistant URL/token not configured for this property", kind="smarthome", retryable=False)
        self.base, self.token = prop.hub_url.rstrip("/"), prop.hub_token

    def _h(self):
        return {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}

    def command(self, device, command, params=None):
        domain = device.entity_id.split(".")[0]
        service = {"set_temperature": "set_temperature"}.get(command, command)
        with logged_call("smarthome", f"{domain}.{service}", request_summary={"entity": device.entity_id}) as rec:
            r = requests.post(f"{self.base}/api/services/{domain}/{service}", headers=self._h(), timeout=10,
                              json={"entity_id": device.entity_id, **(params or {})})
            rec["response"] = {"status": r.status_code}
            if r.status_code >= 400:
                raise IntegrationError(f"Hub rejected command ({r.status_code})", kind="smarthome")
        return self.refresh(device)

    def refresh(self, device):
        r = requests.get(f"{self.base}/api/states/{device.entity_id}", headers=self._h(), timeout=10)
        if r.status_code >= 400:
            raise IntegrationError(f"Hub state read failed ({r.status_code})", kind="smarthome")
        d = r.json()
        st = d.get("state")
        return {"state": {"raw": st, "on": st == "on", "locked": st == "locked", **{k: v for k, v in d.get("attributes", {}).items()
                                                                                    if k in ("brightness", "temperature", "battery_level")}},
                "online": st not in ("unavailable", "unknown"), "simulated": False}


def adapter_for(prop):
    return HomeAssistantAdapter(prop) if prop.hub_type == "home_assistant" else DemoAdapter(prop)
