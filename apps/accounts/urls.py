from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("register/", views.RegisterView.as_view(), name="register"),
    path("csrf/", views.CsrfView.as_view(), name="csrf"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("admin/login/", views.AdminLoginView.as_view(), name="admin-login"),
    path("super-admin/login/", views.SuperAdminLoginView.as_view(), name="super-admin-login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("token/refresh/", views.RefreshView.as_view(), name="token-refresh"),
    path("email/verify/", views.EmailVerificationView.as_view(), name="email-verify"),
    path("password/reset/request/", views.PasswordResetRequestView.as_view(), name="password-reset-request"),
    path("password/reset/", views.PasswordResetView.as_view(), name="password-reset"),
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
