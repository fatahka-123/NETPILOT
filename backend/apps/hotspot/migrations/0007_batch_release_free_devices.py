from django.conf import settings
from django.db import migrations, models
from django.db.models import F


def release_existing(apps, schema_editor):
    # Batches made before releases existed keep working.
    apps.get_model("hotspot", "VoucherBatch").objects.filter(approved_at__isnull=True).update(approved_at=F("created_at"))


class Migration(migrations.Migration):
    dependencies = [
        ("hotspot", "0006_purchase_refunded"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(model_name="voucherbatch", name="approved_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="voucherbatch", name="approved_by", field=models.ForeignKey(
            blank=True, null=True, on_delete=models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="hotspotlocation", name="allowed_free_devices", field=models.TextField(
            blank=True, help_text="MAC addresses allowed online without paying (the venue's own till, camera or access "
            "point), one per line. Anything else that gets free access on the router is flagged.")),
        migrations.RunPython(release_existing, migrations.RunPython.noop),
    ]
