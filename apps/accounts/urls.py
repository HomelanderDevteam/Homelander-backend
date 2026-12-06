# Public route names for this feature.
from django.urls import path

from . import views
from . import email_views

app_name = "accounts"

urlpatterns = [
    # Emailed links target frontend pages; those pages POST uid/token to confirmation APIs.
    path("email/verification/send/", email_views.VerificationSendView.as_view(), name="verification-send"),
    path("email/verification/confirm/", email_views.VerificationConfirmView.as_view(), name="verification-confirm"),
    path("password/reset/", email_views.PasswordResetRequestView.as_view(), name="password-reset"),
    path("password/reset/confirm/", email_views.PasswordResetConfirmView.as_view(), name="password-reset-confirm"),
    path("register/", views.RegisterView.as_view(), name="register"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("token/refresh/", views.RefreshView.as_view(), name="token-refresh"),
    path("me/", views.MeView.as_view(), name="me"),
    path("password/change/", views.ChangePasswordView.as_view(), name="password-change"),
    path("kyc/", views.KYCView.as_view(), name="kyc"),
    path("google/", views.GoogleAuthView.as_view(), name="google-auth"),

]
