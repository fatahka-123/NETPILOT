from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (Branch, BusinessAccount, BusinessAdmin, BusinessServiceRequest, EmployeeAccess, GuestNetwork,
                     ProductivityService)

BusinessAccountSerializer = model_serializer(BusinessAccount)


class BusinessAdminSerializer(model_serializer(BusinessAdmin)):
    user_email = serializers.EmailField(source="user.email", read_only=True)
BranchSerializer = model_serializer(Branch)
EmployeeAccessSerializer = model_serializer(EmployeeAccess)  # synced_to_router: set by staff once applied (see views)
GuestNetworkSerializer = model_serializer(GuestNetwork)
ProductivityServiceSerializer = model_serializer(ProductivityService)
BusinessServiceRequestSerializer = model_serializer(BusinessServiceRequest, read_only=("status", "requested_by"))
