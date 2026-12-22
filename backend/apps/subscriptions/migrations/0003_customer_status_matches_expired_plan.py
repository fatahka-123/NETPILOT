from django.db import migrations
from django.db.models import Exists, OuterRef


def repair(apps, schema_editor):
    """A customer whose only plans have expired is shown as expired, as a normal expiry leaves them (the demo data
    expired one plan without updating its customer)."""
    Customer = apps.get_model("customers", "Customer")
    Subscription = apps.get_model("subscriptions", "Subscription")
    live = Subscription.objects.filter(customer=OuterRef("pk"), status__in=["active", "grace"])
    expired = Subscription.objects.filter(customer=OuterRef("pk"), status="expired")
    Customer.objects.filter(status="active").filter(~Exists(live), Exists(expired)).update(status="expired")


class Migration(migrations.Migration):
    dependencies = [("subscriptions", "0002_awaiting_payment"), ("customers", "0001_initial")]
    operations = [migrations.RunPython(repair, migrations.RunPython.noop)]
