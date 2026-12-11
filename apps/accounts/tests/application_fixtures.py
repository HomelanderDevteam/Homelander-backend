"""Explicit reviewer-role fixtures; production accounts never receive these permissions implicitly."""
from apps.accounts.models import AccountPermission, CustomAccountRole


def grant_review_permissions(user, codes=("verification.review", "agents.verify", "owners.review")):
    role, _ = CustomAccountRole.objects.get_or_create(
        key="test-reviewer", defaults={"name": "Test reviewer", "category": "OPERATIONAL"},
    )
    role.permission_records.add(*AccountPermission.objects.filter(code__in=codes, is_active=True))
    user.custom_roles.add(role)
