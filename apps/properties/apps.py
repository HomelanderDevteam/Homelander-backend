"""Register the listing feature with a stable Django app label."""
from django.apps import AppConfig


class PropertiesConfig(AppConfig):
    name = "apps.properties"
    label = "properties"
    default_auto_field = "django.db.models.BigAutoField"
