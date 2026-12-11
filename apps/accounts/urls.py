# Public route names for this feature.
from django.urls import path

from . import application_views
from . import views
from . import email_views

app_name = "accounts"

urlpatterns = [
    # Emailed links target frontend pages; those pages POST uid/token to confirmation APIs.
    path("email/verification/send/", email_views.VerificationSendView.as_view(), name="verification-send"),
    path("email/verification/resend/", email_views.VerificationResendView.as_view(), name="verification-resend"),
    path("email/verification/confirm/", email_views.VerificationConfirmView.as_view(), name="verification-confirm"),
    path("password/reset/", email_views.PasswordResetRequestView.as_view(), name="password-reset"),
    path("password/reset/confirm/", email_views.PasswordResetConfirmView.as_view(), name="password-reset-confirm"),
    path("register/", views.RegisterView.as_view(), name="register"),
    path("csrf/", views.CsrfView.as_view(), name="csrf"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("admin/login/", views.AdminLoginView.as_view(), name="admin-login"),
    path("super-admin/login/", views.SuperAdminLoginView.as_view(), name="super-admin-login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("token/refresh/", views.RefreshView.as_view(), name="token-refresh"),
    path("email/verify/", views.EmailVerificationView.as_view(), name="email-verify"),
    # Alias for clients using the role branch's reset-request spelling.
    path("password/reset/request/", email_views.PasswordResetRequestView.as_view(), name="password-reset-request"),
    path("me/", views.MeView.as_view(), name="me"),
    path("password/change/", views.ChangePasswordView.as_view(), name="password-change"),
    path("kyc/", views.KYCView.as_view(), name="kyc"),
    path("google/", views.GoogleAuthView.as_view(), name="google-auth"),
    path("admins/", views.AdminListCreateView.as_view(), name="admins"),
    path("admins/<uuid:pk>/", views.AdminDetailView.as_view(), name="admin-detail"),
    path("roles/", views.AccountRoleListCreateView.as_view(), name="roles"),
    path("permissions/", views.PermissionCatalogView.as_view(), name="permissions"),
    path("roles/<uuid:pk>/", views.AccountRoleDetailView.as_view(), name="role-detail"),
    path("users/", views.UserListView.as_view(), name="users"),
    path("users/<uuid:pk>/", views.UserDetailView.as_view(), name="user-detail"),
    path("users/<uuid:pk>/role/", views.UserRoleView.as_view(), name="user-role"),
    path("users/<uuid:pk>/access-roles/", views.UserAccessRoleView.as_view(), name="user-access-roles"),
    path(
        "users/<uuid:pk>/access-roles/<uuid:role_id>/",
        views.UserAccessRoleRevokeView.as_view(),
        name="user-access-role-revoke",
    ),
    path("role-assignments/history/", views.RoleAssignmentHistoryListView.as_view(), name="role-assignment-history"),
    path("super-admins/", views.SuperAdminCreateView.as_view(), name="super-admins"),
    path("audit/", views.SecurityAuditListView.as_view(), name="security-audit"),
]

# Keep staff review routes separate from a user's own KYC submission endpoint.
urlpatterns += [
    path("kyc/admin/documents/<uuid:document_id>/", application_views.KYCAdminDocumentView.as_view(), name="kyc-admin-document"),
    path("kyc/admin/pending/", application_views.KYCAdminPendingListView.as_view(), name="kyc-admin-pending"),
    path("kyc/admin/<uuid:submission_id>/review/", application_views.KYCAdminReviewView.as_view(), name="kyc-admin-review"),
]
