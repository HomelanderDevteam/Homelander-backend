"""Enable only implemented review scopes; keep existing custom role assignments intact."""
from django.db import migrations


def enable_review_permissions(apps, schema_editor):
    Permission = apps.get_model("accounts", "AccountPermission")
    Role = apps.get_model("accounts", "CustomAccountRole")
    using = schema_editor.connection.alias
    definitions = (
        ("verification.review", "Review verification requests", "Review KYC submissions.", "Verification"),
        ("agents.verify", "Verify agents", "Approve or reject agent applications.", "Agent management"),
        ("owners.review", "Review owner applications", "Approve or reject property owner applications.", "Owner management"),
    )
    for code, name, description, group in definitions:
        Permission.objects.using(using).update_or_create(
            code=code, defaults={"name": name, "description": description, "group": group, "is_active": True},
        )
    # The existing Verification Officer template gains only the identity-review scope.
    officer = Role.objects.using(using).filter(key="verification-officer", is_system=True, category="OPERATIONAL").first()
    if officer:
        officer.permission_records.add(Permission.objects.using(using).get(code="verification.review"))


def disable_review_permissions(apps, schema_editor):
    Permission = apps.get_model("accounts", "AccountPermission")
    # Preserve assignments and audit references on rollback; inactive scopes grant no access.
    Permission.objects.using(schema_editor.connection.alias).filter(
        code__in=["verification.review", "agents.verify", "owners.review"],
    ).update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [("accounts", "0011_agentapplication_ownerapplication")]
    operations = [migrations.RunPython(enable_review_permissions, disable_review_permissions)]
