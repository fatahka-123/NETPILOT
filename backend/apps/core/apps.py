from django.apps import AppConfig


def _null_tolerant_fields():
    """Forms send an emptied optional box as null. Accept that the way a person means it:
    blank text stays blank, an untouched optional value keeps its default, and a box that
    really is required says "This field is required." instead of "may not be null"."""
    from rest_framework.fields import Field, empty

    original = Field.validate_empty_values

    def validate_empty_values(self, data):
        if data is None and not self.read_only and not self.allow_null:
            if getattr(self, "allow_blank", False):
                return original(self, "")
            if not self.required:
                return original(self, empty)  # use its default, or leave it unset
            if self.required:
                self.fail("required")
        return original(self, data)

    Field.validate_empty_values = validate_empty_values


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    label = "core"

    def ready(self):
        _null_tolerant_fields()
        from .logfilters import install

        install()  # never write Safaricom's secret confirmation code into the logs
