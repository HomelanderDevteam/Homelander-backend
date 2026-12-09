from rest_framework.permissions import BasePermission, IsAuthenticated

from .models import CustomAccountRole, User


def has_legacy_admin_user_access(user):
    if user.role != User.Role.ADMIN:
        return False
    has_operational_role = user.custom_roles.filter(
        category=CustomAccountRole.Category.OPERATIONAL,
        is_active=True,
    ).exists()
    return not has_operational_role


class CanViewUsers(IsAuthenticated, BasePermission):
    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        user = request.user
        return (
            user.role == User.Role.SUPER_ADMIN
            or has_legacy_admin_user_access(user)
            or user.has_access_permission("users.view")
            or user.has_access_permission("users.manage_status")
        )


class CanManageUsers(IsAuthenticated, BasePermission):
    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        user = request.user
        return (
            user.role == User.Role.SUPER_ADMIN
            or has_legacy_admin_user_access(user)
            or user.has_access_permission("users.manage_status")
        )


class IsSuperAdmin(IsAuthenticated, BasePermission):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role == User.Role.SUPER_ADMIN
