from rest_framework.permissions import BasePermission, IsAuthenticated

from .models import CustomAccountRole, User


# Retain legacy Admin access only until operational roles explicitly scope that account.
def has_legacy_admin_user_access(user):
    if user.role != User.Role.ADMIN:
        return False
    has_operational_role = user.custom_roles.filter(
        category=CustomAccountRole.Category.OPERATIONAL,
    ).exists()
    # Disabling an assigned operational role must not restore legacy broad Admin access.
    return not has_operational_role


# Allow only accounts with the effective right to inspect normal user records.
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


# Require status-management access before activating or deactivating normal users.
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


# Restrict administrative account and role management to the highest account level.
class IsSuperAdmin(IsAuthenticated, BasePermission):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role == User.Role.SUPER_ADMIN


class HasVerifiedEmail(BasePermission):
    """KYC requires proof of ownership of the current account address."""
    message = "Verify your email address before accessing KYC."

    def has_permission(self, request, view):
        return bool(request.user.is_authenticated and request.user.email_verified)
