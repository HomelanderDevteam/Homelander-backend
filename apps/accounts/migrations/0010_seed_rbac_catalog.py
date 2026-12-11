from django.db import migrations


PERMISSIONS = (
    ("users.view", "View user accounts", "View registered user account details.", "User management"),
    ("users.create", "Create user accounts", "Create user accounts through an administrative workflow.", "User management"),
    ("users.update", "Update user accounts", "Update other users' account details.", "User management"),
    ("users.delete", "Delete user accounts", "Permanently delete user accounts.", "User management"),
    ("users.suspend", "Suspend user accounts", "Suspend normal user accounts.", "User management"),
    ("users.activate", "Activate user accounts", "Activate normal user accounts.", "User management"),
    ("users.manage_status", "Manage user status", "Activate or deactivate normal user accounts.", "User management"),
    ("users.verify", "Verify user accounts", "Verify user account identity or status.", "User management"),
    ("properties.view", "View properties", "View property records.", "Property management"),
    ("properties.create", "Create properties", "Create property records.", "Property management"),
    ("properties.update", "Update properties", "Update property records.", "Property management"),
    ("properties.delete", "Delete properties", "Delete property records.", "Property management"),
    ("properties.approve", "Approve properties", "Approve property listings.", "Property management"),
    ("properties.reject", "Reject properties", "Reject property listings.", "Property management"),
    ("properties.archive", "Archive properties", "Archive property listings.", "Property management"),
    ("verification.view", "View verification requests", "View verification submissions.", "Verification"),
    ("verification.review", "Review verification requests", "Review verification submissions.", "Verification"),
    ("verification.approve", "Approve verification requests", "Approve verification submissions.", "Verification"),
    ("verification.reject", "Reject verification requests", "Reject verification submissions.", "Verification"),
    ("verification.request_documents", "Request verification documents", "Request additional verification documents.", "Verification"),
    ("agents.view", "View agents", "View agent profiles and applications.", "Agent management"),
    ("agents.create", "Create agents", "Create agent records.", "Agent management"),
    ("agents.verify", "Verify agents", "Verify agent applications.", "Agent management"),
    ("agents.manage", "Manage agents", "Manage agent accounts and assignments.", "Agent management"),
    ("enquiries.view", "View enquiries", "View property enquiries.", "Enquiries"),
    ("enquiries.assign", "Assign enquiries", "Assign enquiries to agents or teams.", "Enquiries"),
    ("enquiries.respond", "Respond to enquiries", "Respond to property enquiries.", "Enquiries"),
    ("enquiries.manage", "Manage enquiries", "Manage enquiry workflows.", "Enquiries"),
    ("transactions.view", "View transactions", "View transaction records.", "Transactions"),
    ("transactions.review", "Review transactions", "Review transaction records.", "Transactions"),
    ("transactions.manage", "Manage transactions", "Manage transaction workflows.", "Transactions"),
    ("finance.view", "View finance records", "View financial records and summaries.", "Finance"),
    ("finance.reconcile", "Reconcile finance records", "Reconcile financial records.", "Finance"),
    ("finance.report", "View finance reports", "View financial reports.", "Finance"),
    ("finance.manage", "Manage finance records", "Manage financial records.", "Finance"),
    ("content.view", "View content", "View managed content.", "Content management"),
    ("content.create", "Create content", "Create managed content.", "Content management"),
    ("content.update", "Update content", "Update managed content.", "Content management"),
    ("content.publish", "Publish content", "Publish managed content.", "Content management"),
    ("content.delete", "Delete content", "Delete managed content.", "Content management"),
    ("analytics.view", "View analytics", "View analytics and performance data.", "Analytics"),
    ("analytics.export", "Export analytics", "Export analytics and performance data.", "Analytics"),
    ("roles.view", "View roles", "View role definitions.", "Role management"),
    ("roles.create", "Create roles", "Create role definitions.", "Role management"),
    ("roles.update", "Update roles", "Update role definitions.", "Role management"),
    ("roles.delete", "Delete roles", "Delete role definitions.", "Role management"),
    ("roles.assign", "Assign roles", "Assign roles to accounts.", "Role management"),
    ("roles.manage", "Manage roles", "Create, update, delete, and assign custom roles.", "Role management"),
    ("audit.view", "View security audit events", "Review security-sensitive account events.", "Audit management"),
    ("audit.export", "Export audit events", "Export security audit events.", "Audit management"),
    ("settings.view", "View system settings", "View system configuration.", "System configuration"),
    ("settings.update", "Update system settings", "Update system configuration.", "System configuration"),
    ("admins.manage", "Manage admin accounts", "Create or deactivate Admin accounts.", "User management"),
)

ASSIGNABLE_PERMISSIONS = {"users.view", "users.manage_status"}

SYSTEM_ROLES = (
    ("buyer", "Buyer", "MARKETPLACE", "Search properties and submit enquiries."),
    ("property-owner", "Property Owner", "MARKETPLACE", "Manage owned property listings."),
    ("agent", "Agent", "MARKETPLACE", "Manage assigned properties and clients."),
    ("property-developer", "Property Developer", "MARKETPLACE", "Manage development projects."),
    ("verified-property-owner", "Verified Property Owner", "MARKETPLACE", "Manage verified property listings."),
    ("corporate-client", "Corporate Client", "MARKETPLACE", "Manage corporate property enquiries."),
    ("property-manager", "Property Manager", "OPERATIONAL", "Manage property operations."),
    ("verification-officer", "Verification Officer", "OPERATIONAL", "Review verification submissions."),
    ("customer-support", "Customer Support", "OPERATIONAL", "Assist users with support requests."),
    ("content-manager", "Content Manager", "OPERATIONAL", "Manage published content."),
    ("finance-officer", "Finance Officer", "OPERATIONAL", "Review finance and reconciliation workflows."),
    ("moderator", "Moderator", "OPERATIONAL", "Review user-submitted content and reports."),
    ("compliance-officer", "Compliance Officer", "OPERATIONAL", "Review compliance workflows."),
    ("sales-manager", "Sales Manager", "OPERATIONAL", "Manage sales operations."),
    ("marketing-manager", "Marketing Manager", "OPERATIONAL", "Manage marketing operations."),
    ("inspection-officer", "Inspection Officer", "OPERATIONAL", "Coordinate property inspections."),
    ("legal-officer", "Legal Officer", "OPERATIONAL", "Review legal documentation."),
    ("data-analyst", "Data Analyst", "OPERATIONAL", "Review analytics and reporting."),
    ("operations-manager", "Operations Manager", "OPERATIONAL", "Coordinate operational workflows."),
    ("developer-manager", "Developer Manager", "OPERATIONAL", "Manage property developer relationships."),
    ("auditor", "Auditor", "OPERATIONAL", "Review audit and compliance records."),
    ("technical-admin", "Technical Admin", "OPERATIONAL", "Support technical operations."),
)


def seed_rbac_catalog(apps, schema_editor):
    AccountPermission = apps.get_model("accounts", "AccountPermission")
    CustomAccountRole = apps.get_model("accounts", "CustomAccountRole")

    for code, name, description, group in PERMISSIONS:
        AccountPermission.objects.get_or_create(
            code=code,
            defaults={
                "name": name,
                "description": description,
                "group": group,
                "is_active": code in ASSIGNABLE_PERMISSIONS,
            },
        )

    for key, name, category, description in SYSTEM_ROLES:
        if CustomAccountRole.objects.filter(key=key).exists():
            continue
        if CustomAccountRole.objects.filter(name__iexact=name).exists():
            continue
        CustomAccountRole.objects.create(
            key=key,
            name=name,
            category=category,
            description=description,
            is_system=True,
            is_active=True,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0009_rbac_catalog_and_history"),
    ]

    operations = [
        migrations.RunPython(seed_rbac_catalog, migrations.RunPython.noop),
    ]
