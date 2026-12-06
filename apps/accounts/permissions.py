"""Permissions shared by endpoints that require ownership of the current email."""
from rest_framework.permissions import BasePermission


class HasVerifiedEmail(BasePermission):
    message = "Verify your email address before accessing KYC."

    def has_permission(self, request, view):
        # Authentication runs first; never accept a verification flag supplied by the client.
        return bool(request.user.is_authenticated and request.user.email_verified)
