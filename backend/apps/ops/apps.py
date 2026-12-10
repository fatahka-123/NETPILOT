from django.apps import AppConfig


class OpsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ops"
    label = "ops"
    verbose_name = "Operations tools"

    def ready(self):
        from . import signals  # noqa: F401
