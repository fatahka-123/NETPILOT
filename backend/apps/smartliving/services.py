from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from .adapters import COMMANDS, adapter_for
from .models import Automation, DeviceEvent, PropertyMember, SmartDevice


def member_role(user, prop):
    if prop.owner_id == user.pk:
        return "owner", True
    m = PropertyMember.objects.filter(property=prop, user=user).first()
    if not m or (m.access_expires_at and m.access_expires_at < timezone.now()):
        return None, False
    return m.role, m.can_control_locks


def send_command(user, device, command, params=None, source="user"):
    if command not in COMMANDS:
        raise ValidationError({"command": f"Unsupported. Use one of {sorted(COMMANDS)}"})
    if user is not None:
        role, locks = member_role(user, device.property)
        if not role:
            raise PermissionDenied()
        if device.device_type == "lock" and command in ("lock", "unlock") and not locks:
            raise PermissionDenied("You don't have permission to control locks.")
        if role == "guest" and device.device_type in ("lock", "camera"):
            raise PermissionDenied()
    ad = adapter_for(device.property)
    result = ad.command(device, command, params)
    device.state = result["state"]
    device.last_seen_at = timezone.now()
    device.save(update_fields=["state", "last_seen_at"])
    DeviceEvent.objects.create(device=device, event=command, data=params or {}, source=source, is_simulated=result.get("simulated", False))
    return result


def _conditions_ok(auto):
    now = timezone.localtime().time()
    for c in auto.conditions or []:
        if c.get("type") == "time_between":
            f, t = c["from"], c["to"]
            n = now.strftime("%H:%M")
            if f <= t and not (f <= n <= t):
                return False
            if f > t and not (n >= f or n <= t):
                return False
    return True


def run_automation(auto, trigger_event=None):
    if not auto.is_active or not _conditions_ok(auto):
        return []
    results = []
    for a in auto.actions:
        dev = SmartDevice.objects.filter(pk=a.get("device"), property=auto.property).first()
        if dev:
            try:
                results.append(send_command(None, dev, a.get("command"), a.get("params"), source="automation"))
            except Exception as exc:  # noqa: BLE001
                results.append({"error": str(exc)})
    auto.last_run_at = timezone.now()
    auto.save(update_fields=["last_run_at"])
    if auto.notify:
        from apps.notifications.services import notify

        notify(auto.property.owner, "generic", {"title": f"Automation ran: {auto.name}", "body": trigger_event or ""}, channels=["in_app"])
    return results


def handle_device_event(device, event, data=None, simulated=False):
    DeviceEvent.objects.create(device=device, event=event, data=data or {}, source="hub", is_simulated=simulated)
    mapping = {"motion": "motion", "opened": "door_open", "state_changed": "device_state"}
    trig = mapping.get(event)
    if trig:
        for auto in Automation.objects.filter(property=device.property, trigger_type=trig, trigger_device=device, is_active=True):
            run_automation(auto, f"{device.name}: {event}")
    if event in ("opened", "motion") and device.device_type in ("sensor_door", "sensor_motion"):
        from apps.notifications.services import notify

        notify(device.property.owner, "security_alert", {"message": f"{device.name}: {event}"}, channels=["in_app", "push"])


def run_scheduled():
    now = timezone.localtime()
    day = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][now.weekday()]
    n = 0
    for auto in Automation.objects.filter(trigger_type="schedule", is_active=True, schedule_time__hour=now.hour,
                                          schedule_time__minute=now.minute):
        if auto.schedule_days and day not in auto.schedule_days:
            continue
        if auto.last_run_at and (now - auto.last_run_at).total_seconds() < 90:
            continue
        run_automation(auto, "schedule")
        n += 1
    return n
