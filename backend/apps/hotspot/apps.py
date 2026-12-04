from django.apps import AppConfig


class HotspotConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.hotspot"
    label = "hotspot"

    def ready(self):
        from . import signals  # noqa: F401
