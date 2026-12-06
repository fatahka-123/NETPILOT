"""Owner's policy (6 Dec 2026): no free hours after a plan ends. Access stops the moment paid time runs out."""
from django.db import migrations


def no_grace(apps, schema_editor):
    SystemSetting = apps.get_model("core", "SystemSetting")
    SystemSetting.objects.filter(key="subscriptions.grace_hours").update(
        value=0, description="Free hours after a plan ends before access stops (0 = stop at once; owner policy: no free use)")
    InternetPackage = apps.get_model("catalog", "InternetPackage")
    InternetPackage.objects.filter(grace_hours__gt=0).update(grace_hours=None)


class Migration(migrations.Migration):
    dependencies = [("core", "0006_inbox_state"), ("catalog", "0004_hotspot_admin")]
    operations = [migrations.RunPython(no_grace, migrations.RunPython.noop)]
