"""Enable the property moderation scopes implemented by this app, without activating future APIs."""
from django.db import migrations


CODES = ["properties.view", "properties.approve", "properties.reject", "properties.archive"]


def enable_permissions(apps, schema_editor):
    Permission = apps.get_model("accounts", "AccountPermission")
    Role = apps.get_model("accounts", "CustomAccountRole")
    using = schema_editor.connection.alias
    for code in CODES:
        Permission.objects.using(using).update_or_create(code=code, defaults={
            "name": code.replace("properties.", "").title() + " properties",
            "description": "Scoped property listing moderation.", "group": "Property management", "is_active": True,
        })
    # The existing operational Property Manager template is now backed by real endpoints.
    role = Role.objects.using(using).filter(key="property-manager", is_system=True, category="OPERATIONAL").first()
    if role:
        role.permission_records.add(*Permission.objects.using(using).filter(code__in=CODES))


def disable_permissions(apps, schema_editor):
    Permission = apps.get_model("accounts", "AccountPermission")
    Permission.objects.using(schema_editor.connection.alias).filter(code__in=CODES).update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [("properties", "0001_initial"), ("accounts", "0012_application_review_permissions")]
    operations = [migrations.RunPython(enable_permissions, disable_permissions)]
