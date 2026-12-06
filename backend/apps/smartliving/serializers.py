from rest_framework import serializers

from apps.core.api import UserByContactField, model_serializer

from .models import Automation, DeviceEvent, DeviceGroup, Property, PropertyMember, Room, SmartDevice

PropertyMemberSerializer = model_serializer(PropertyMember, extra={"user": UserByContactField(), "user_name": serializers.CharField(source="user.get_full_name", read_only=True)})
RoomSerializer = model_serializer(Room)
SmartDeviceSerializer = model_serializer(SmartDevice, read_only=("state", "is_online", "last_seen_at"))
DeviceGroupSerializer = model_serializer(DeviceGroup)
AutomationSerializer = model_serializer(Automation, read_only=("last_run_at",))
DeviceEventSerializer = model_serializer(DeviceEvent)


class PropertySerializer(serializers.ModelSerializer):
    hub_token = serializers.CharField(write_only=True, required=False, allow_blank=True)
    device_count = serializers.IntegerField(source="devices.count", read_only=True)

    class Meta:
        model = Property
        exclude = ["_hub_token"]
        read_only_fields = ["owner", "public_id", "is_demo"]

    def _save(self, inst, data):
        tok = data.pop("hub_token", None)
        for k, v in data.items():
            setattr(inst, k, v)
        if tok:
            inst.hub_token = tok
        inst.save()
        return inst

    def create(self, data):
        return self._save(Property(), data)

    def update(self, inst, data):
        return self._save(inst, data)
