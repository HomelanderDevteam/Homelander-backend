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


def can_review(user, permission):
    """Review authority is explicit: is_staff and legacy Admin status alone are insufficient."""
    return bool(user.is_authenticated and user.is_active and user.email_verified
                and (user.role == User.Role.SUPER_ADMIN
                     or (user.role == User.Role.ADMIN and user.has_access_permission(permission))))


class CanReviewKYC(BasePermission):
    """Use the same identity-review scope in the API, Django admin, and service layer."""
    message = "KYC review permission is required."

    def has_permission(self, request, view):
        return can_review(request.user, "verification.review")


class CanReviewApplications(BasePermission):
    """Route review permissions by application type; list results are scoped separately."""
    message = "Application review permission is required."

    def has_permission(self, request, view):
        kind = view.kwargs.get("application_type") or request.query_params.get("type")
        codes = {"agent": ["agents.verify"], "owner": ["owners.review"]}.get(
            kind, ["agents.verify", "owners.review"])
        return any(can_review(request.user, code) for code in codes)
