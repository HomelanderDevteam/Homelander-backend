from rest_framework.permissions import BasePermission, IsAuthenticated

from .models import User


class IsAdminOrSuperAdmin(IsAuthenticated, BasePermission):
    def has_permission(self, request, view):
        return (
            super().has_permission(request, view)
            and request.user.role in (User.Role.ADMIN, User.Role.SUPER_ADMIN)
        )


class IsSuperAdmin(IsAuthenticated, BasePermission):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role == User.Role.SUPER_ADMIN
