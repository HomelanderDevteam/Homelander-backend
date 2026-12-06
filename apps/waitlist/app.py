from django.apps import AppConfig


# Declare the waitlist application name and default primary-key type.
class WaitlistConfig(AppConfig):
    name = "apps.waitlist"
    label = "waitlist"
    verbose_name = "Waitlist"
    default_auto_field = "django.db.models.BigAutoField"