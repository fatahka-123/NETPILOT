from django.db import migrations

PAGES = [
    ("registration-info", "Before you register", "To get online, buy a Wi-Fi package with M-Pesa on the sign-in page, or enter a "
     "voucher code you bought from one of our agents.\n\nKeep your code: you can use it again until its time is up."),
    ("buy-voucher", "How to buy a voucher", "Pay with M-Pesa straight from the Wi-Fi sign-in page, or buy a printed code from "
     "any NetPilot agent near you."),
    ("announcement", "Announcement", ""),
    ("terms", "Terms and conditions", "By using NetPilot internet you agree to use it lawfully and not to share or resell "
     "access. Packages are prepaid and time starts at first sign-in. We may suspend access that is abused."),
    ("privacy", "Privacy policy", "We keep your phone number, device address (MAC) and usage records to provide the "
     "service, prevent fraud and meet the law. We never sell your data. Ask us anytime to see or delete it."),
]


def add(apps, schema_editor):
    SitePage = apps.get_model("ops", "SitePage")
    for slug, title, body in PAGES:
        SitePage.objects.get_or_create(slug=slug, defaults={"title": title, "body": body})


class Migration(migrations.Migration):
    dependencies = [("ops", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
