from django.conf import settings
from django.db import models

from apps.core.crypto import decrypt_value, encrypt_value
from apps.core.models import TimeStampedModel


class Property(TimeStampedModel):
    TYPE_CHOICES = [("home", "Home"), ("apartment", "Apartment"), ("office", "Office"), ("rental", "Rental property")]
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="smart_properties")
    name = models.CharField(max_length=120)
    property_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default="home")
    location = models.ForeignKey("customers.ServiceLocation", on_delete=models.SET_NULL, null=True, blank=True)
    package = models.ForeignKey("subscriptions.Subscription", on_delete=models.SET_NULL, null=True, blank=True)
    hub_type = models.CharField(max_length=20, default="demo", choices=[("demo", "Demo (simulated devices)"),
                                                                         ("home_assistant", "Home Assistant hub (Matter/Zigbee/Wi-Fi)")])
    hub_url = models.URLField(blank=True)
    _hub_token = models.TextField(blank=True, db_column="hub_token")

    @property
    def hub_token(self):
        return decrypt_value(self._hub_token)

    @hub_token.setter
    def hub_token(self, v):
        self._hub_token = encrypt_value(v)

    def __str__(self):
        return self.name


class PropertyMember(TimeStampedModel):
    ROLE_CHOICES = [("admin", "Admin"), ("member", "Household member"), ("guest", "Guest"), ("tenant", "Tenant")]
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="smart_memberships")
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default="member")
    can_control_locks = models.BooleanField(default=False)
    access_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("property", "user")


class Room(TimeStampedModel):
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="rooms")
    name = models.CharField(max_length=80)
    floor = models.CharField(max_length=20, blank=True)


class SmartDevice(TimeStampedModel):
    TYPE_CHOICES = [("light", "Smart light"), ("plug", "Smart plug"), ("camera", "Smart camera"), ("doorbell", "Smart doorbell"),
                    ("sensor_motion", "Motion sensor"), ("sensor_door", "Door/window sensor"), ("sensor_temp", "Temperature sensor"),
                    ("thermostat", "Thermostat"), ("lock", "Smart lock")]
    PROTOCOL_CHOICES = [("matter", "Matter"), ("wifi", "Wi-Fi"), ("zigbee", "Zigbee"), ("zwave", "Z-Wave"), ("thread", "Thread")]
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="devices")
    room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, blank=True, related_name="devices")
    name = models.CharField(max_length=100)
    device_type = models.CharField(max_length=15, choices=TYPE_CHOICES)
    protocol = models.CharField(max_length=8, choices=PROTOCOL_CHOICES, default="matter")
    manufacturer = models.CharField(max_length=80, blank=True)
    entity_id = models.CharField(max_length=120, blank=True, help_text="Hub entity id, e.g. light.living_room")
    state = models.JSONField(default=dict, blank=True)
    is_online = models.BooleanField(default=True)
    battery_percent = models.PositiveSmallIntegerField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    assigned_to = models.ForeignKey(PropertyMember, on_delete=models.SET_NULL, null=True, blank=True)


class DeviceGroup(TimeStampedModel):
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="groups")
    name = models.CharField(max_length=80)
    devices = models.ManyToManyField(SmartDevice, related_name="groups")


class Automation(TimeStampedModel):
    TRIGGER_CHOICES = [("schedule", "Schedule"), ("motion", "Motion detected"), ("door_open", "Door/window opened"),
                       ("device_state", "Device state change"), ("sunset", "Sunset"), ("manual", "Manual (scene)")]
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="automations")
    name = models.CharField(max_length=120)
    trigger_type = models.CharField(max_length=15, choices=TRIGGER_CHOICES)
    trigger_device = models.ForeignKey(SmartDevice, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    schedule_time = models.TimeField(null=True, blank=True)
    schedule_days = models.JSONField(default=list, blank=True)
    conditions = models.JSONField(default=list, blank=True, help_text='[{"type":"time_between","from":"18:00","to":"23:00"}]')
    actions = models.JSONField(default=list, help_text='[{"device": 3, "command": "turn_on", "params": {"brightness": 80}}]')
    notify = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    last_run_at = models.DateTimeField(null=True, blank=True)


class DeviceEvent(models.Model):
    device = models.ForeignKey(SmartDevice, on_delete=models.CASCADE, related_name="events")
    event = models.CharField(max_length=40)
    data = models.JSONField(default=dict, blank=True)
    source = models.CharField(max_length=15, default="hub")
    is_simulated = models.BooleanField(default=False)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-at"]
