"""Explicit operational scopes authorize moderation; marketplace roles authorize management."""
from rest_framework.permissions import BasePermission
from apps.accounts.permissions import can_review


def staff_can(user, scope):
    """Reuse active/verified Admin checks without granting the legacy user-management fallback."""
    return can_review(user, "properties." + scope)


class IsPropertyStaff(BasePermission):
    message = "The required property-management permission is missing."

    def has_permission(self, request, view):
        return staff_can(request.user, view.property_scope)
