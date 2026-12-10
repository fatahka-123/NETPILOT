from django.db import migrations


def add(apps, schema_editor):
    apps.get_model("ops", "SitePage").objects.get_or_create(slug="voucher-card", defaults={
        "title": "Voucher card wording",
        "body": "[[plan]] · [[price]]\nCode: [[voucher_code]]\nConnect to our Wi-Fi and enter the code."})


class Migration(migrations.Migration):
    dependencies = [("ops", "0003_sentreminder")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
