"""Regression checks at the boundaries between the original API and incoming RBAC."""
from urllib.parse import parse_qs, urlsplit

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from apps.accounts.auth_cookies import REFRESH_COOKIE

from apps.accounts import services
from apps.accounts.models import CustomAccountRole, User


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class RBACIntegrationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.user = User.objects.create_user("user@example.com", "Original-Test-Password-123")

    def token_from_mail(self):
        link = next(line for line in mail.outbox[-1].body.splitlines() if line.startswith("http"))
        return {key: values[0] for key, values in parse_qs(urlsplit(link).query).items()}

    # Verify that unverified user can resend then verify and login using existing email field.
    def test_unverified_user_can_resend_then_verify_and_login_using_existing_email_field(self):
        # Verification-before-login must not prevent requesting a replacement link.
        payload = {"email": self.user.email, "password": "Original-Test-Password-123"}
        self.assertEqual(self.client.post("/api/v1/auth/login/", payload).status_code, 403)
        sent = self.client.post("/api/v1/auth/email/verification/resend/", {"email": self.user.email})
        missing = self.client.post("/api/v1/auth/email/verification/resend/", {"email": "unknown@example.com"})
        self.assertEqual(sent.data, missing.data)
        verified = self.client.post("/api/v1/auth/email/verification/confirm/", self.token_from_mail())
        self.assertEqual(verified.status_code, 200, verified.data)
        login = self.client.post("/api/v1/auth/login/", payload)
        self.assertEqual(login.status_code, 200, login.data)
        self.assertEqual(login.data["user"]["role"], "USER")

    # Verify that disabled operational role does not grant broader admin access.
    def test_disabled_operational_role_does_not_grant_broader_admin_access(self):
        admin = User.objects.create_user("admin@example.com", role=User.Role.ADMIN, email_verified=True)
        role = CustomAccountRole.objects.create(name="Restricted staff", key="restricted-staff", category="OPERATIONAL", is_active=False)
        admin.custom_roles.add(role)
        self.client.force_authenticate(admin)
        self.assertEqual(self.client.get("/api/v1/auth/users/").status_code, 403)

    # Verify that role assignment revokes real bearer and refresh tokens.
    def test_role_assignment_revokes_real_bearer_and_refresh_tokens(self):
        # force_authenticate alone would not exercise the auth_version check.
        self.user.email_verified = True
        self.user.save()
        tokens = services.issue_tokens_for_user(self.user)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + tokens["access"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 200)
        root = User.objects.create_superuser("root@example.com", email_verified=True)
        role = services.create_custom_account_role(actor=root, name="Viewer", permissions=["users.view"])
        services.assign_custom_account_roles(actor=root, user=self.user, roles=[role])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}).status_code, 401)

    # Verify that reset token cannot verify through role branch alias.
    def test_reset_token_cannot_verify_through_role_branch_alias(self):
        self.client.post("/api/v1/auth/password/reset/", {"email": self.user.email})
        self.assertEqual(self.client.post("/api/v1/auth/email/verify/", self.token_from_mail()).status_code, 400)

    # Verify that conflicting email and identifier are rejected.
    def test_conflicting_email_and_identifier_are_rejected(self):
        response = self.client.post("/api/v1/auth/login/", {
            "identifier": "other@example.com", "email": self.user.email, "password": "Original-Test-Password-123",
        })
        self.assertEqual(response.status_code, 400)

    # Verify that cookie refresh and logout without origin still require csrf.
    def test_cookie_refresh_and_logout_without_origin_still_require_csrf(self):
        self.user.email_verified = True
        self.user.save()
        tokens = services.issue_tokens_for_user(self.user)
        browser = APIClient(enforce_csrf_checks=True)
        browser.cookies[REFRESH_COOKIE] = tokens["refresh"]
        self.assertEqual(browser.post("/api/v1/auth/token/refresh/", {}).status_code, 403)
        self.assertEqual(browser.post("/api/v1/auth/logout/", {}).status_code, 403)

    # Verify that empty user status patch is safe.
    def test_empty_user_status_patch_is_safe(self):
        root = User.objects.create_superuser("root@example.com", email_verified=True)
        self.client.force_authenticate(root)
        response = self.client.patch(f"/api/v1/auth/users/{self.user.pk}/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["is_active"])
