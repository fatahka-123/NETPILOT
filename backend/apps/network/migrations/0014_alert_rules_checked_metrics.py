"""Alert rules are now checked. Rules for metrics NetPilot can't measure (router offline and Starlink down are always
alerted anyway) are switched off so the list only shows rules that do something."""
from django.db import migrations

CHECKED = ("cpu", "memory", "bandwidth", "latency", "packet_loss")


def forwards(apps, schema_editor):
    AlertRule = apps.get_model("network", "AlertRule")
    AlertRule.objects.exclude(metric__in=CHECKED).update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [("network", "0013_device_jobs_snmp_templates")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
