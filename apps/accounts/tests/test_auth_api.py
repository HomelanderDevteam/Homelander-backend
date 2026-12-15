from django.contrib.auth import authenticate
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase
from rest_framework.throttling import ScopedRateThrottle
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from apps.accounts import services
from apps.accounts.models import CustomAccountRole, SecurityAuditEvent, User

PASSWORD = "Sup3r-Secret-Pass"


# Create a reusable account fixture with optional field overrides.
def make_user(phone="08012345678", email="ada@example.com", password=PASSWORD, **extra):
    # Most authentication tests need an already verified account; registration tests start unverified.
    extra.setdefault("email_verified", True)
    return User.objects.create_user(
        email=email,
        password=password,
        first_name="Ada",
        last_name="Obi",
        phone_number=phone,
        **extra,
    )


# Regression checks for BaseAPITest using isolated test fixtures.
class BaseAPITest(APITestCase):
    # Prepare a fresh client, account, or isolated storage for each test.
    def setUp(self):
        cache.clear()  # throttle counters live in the cache

    # Attach the access token using the Bearer authorization scheme.
    def auth(self, access):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")


# Regression checks for RegisterTests using isolated test fixtures.
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class RegisterTests(BaseAPITest):
    url = "/api/v1/auth/register/"
    payload = {
        "first_name": "Ada", "last_name": "Obi", "phone_number": "0801 234 5678",
        "email": "Ada@Example.com", "password": PASSWORD, "password_confirm": PASSWORD,
    }

    # Verify that register creates user and requires email verification.
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_register_creates_user_and_requires_email_verification(self):
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["user"]["phone_number"], "+2348012345678")
        self.assertEqual(response.data["user"]["email"], "ada@example.com")
        self.assertEqual(response.data["user"]["role"], User.Role.USER)
        self.assertEqual(response.data["user"]["user_id"], "HML-USR-000001")
        self.assertFalse(response.data["user"]["email_verified"])
        self.assertNotIn("access", response.data)
        self.assertGreaterEqual(len(mail.outbox), 1)
        self.assertNotIn("password", response.data["user"])

    # Verify that verification issues session and token works on protected endpoint.
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_verification_issues_session_and_token_works_on_protected_endpoint(self):
        response = self.client.post(self.url, self.payload, format="json")
        link = urlparse(next(line for line in mail.outbox[-1].body.splitlines() if line.startswith("http")))
        token_data = parse_qs(link.query)
        verified = self.client.post(
            "/api/v1/auth/email/verify/",
            {"uid": token_data["uid"][0], "token": token_data["token"][0]},
            format="json",
        )
        self.assertEqual(verified.status_code, 200, verified.data)
        self.auth(verified.data["access"])
        me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["first_name"], "Ada")

    # Verify that email is required.
    def test_email_is_required(self):
        payload = {**self.payload}
        del payload["email"]
        response = self.client.post(self.url, payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("email", response.data)

    # Verify that cannot make yourself staff or admin.
    def test_cannot_make_yourself_staff_or_admin(self):
        payload = {**self.payload, "is_staff": True, "is_superuser": True, "role": "admin", "is_active": False}
        response = self.client.post(self.url, payload, format="json")
        self.assertEqual(response.status_code, 201)
        user = User.objects.get(phone_number="+2348012345678")
        self.assertEqual(user.role, User.Role.USER)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.is_active)

    # Verify that duplicate phone in any format is rejected.
    def test_duplicate_phone_in_any_format_is_rejected(self):
        make_user()
        response = self.client.post(self.url, {**self.payload, "phone_number": "+234 801 234 5678", "email": "x@y.com"},
                                    format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("phone_number", response.data)

    # Verify that duplicate email is rejected regardless of case.
    def test_duplicate_email_is_rejected_regardless_of_case(self):
        make_user(phone="08099999999")
        response = self.client.post(self.url, {**self.payload, "email": "ADA@example.com"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.data)

    # Verify that password mismatch is rejected.
    def test_password_mismatch_is_rejected(self):
        response = self.client.post(self.url, {**self.payload, "password_confirm": "different"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("password_confirm", response.data)

    # Verify that weak passwords are rejected.
    def test_weak_passwords_are_rejected(self):
        for weak in ["short1", "12345678", "password", "08012345678"]:
            response = self.client.post(self.url, {**self.payload, "password": weak, "password_confirm": weak},
                                        format="json")
            self.assertEqual(response.status_code, 400, weak)
            self.assertIn("password", response.data, weak)

    # Verify that invalid phone is rejected.
    def test_invalid_phone_is_rejected(self):
        response = self.client.post(self.url, {**self.payload, "phone_number": "12345"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("phone_number", response.data)

    # Verify that missing fields are reported.
    def test_missing_fields_are_reported(self):
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, 400)
        for field in ["first_name", "last_name", "email", "password", "password_confirm"]:
            self.assertIn(field, response.data)

    # Verify that expired or garbage token does not block registration.
    def test_expired_or_garbage_token_does_not_block_registration(self):
        self.auth("not-a-real-token")
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 201)


# Regression checks for LoginTests using isolated test fixtures.
class LoginTests(BaseAPITest):
    url = "/api/v1/auth/login/"

    # Prepare a fresh client, account, or isolated storage for each test.
    def setUp(self):
        super().setUp()
        self.user = make_user()

    # Verify that login with phone in different formats.
    def test_login_with_phone_in_different_formats(self):
        for identifier in ["08012345678", "+2348012345678", "0801 234 5678"]:
            response = self.client.post(self.url, {"identifier": identifier, "password": PASSWORD}, format="json")
            self.assertEqual(response.status_code, 200, identifier)
            self.assertEqual(response.data["user"]["id"], str(self.user.id))

    # Verify that login with email case insensitive.
    def test_login_with_email_case_insensitive(self):
        response = self.client.post(self.url, {"identifier": "ADA@example.com", "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

    # Verify that login sets last login.
    def test_login_sets_last_login(self):
        self.assertIsNone(User.objects.get(pk=self.user.pk).last_login)
        self.client.post(self.url, {"identifier": "08012345678", "password": PASSWORD}, format="json")
        self.assertIsNotNone(User.objects.get(pk=self.user.pk).last_login)

    # Verify that wrong password and unknown user give the same error.
    def test_wrong_password_and_unknown_user_give_the_same_error(self):
        wrong = self.client.post(self.url, {"identifier": "08012345678", "password": "nope"}, format="json")
        unknown = self.client.post(self.url, {"identifier": "08000000000", "password": "nope"}, format="json")
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(wrong.data["detail"], unknown.data["detail"])

    # Verify that inactive user is blocked with clear message.
    def test_inactive_user_is_blocked_with_clear_message(self):
        self.user.is_active = False
        self.user.save()
        response = self.client.post(self.url, {"identifier": "08012345678", "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["detail"].code, "account_disabled")

    # Verify that inactive user with wrong password is not told the account is disabled.
    def test_inactive_user_with_wrong_password_is_not_told_the_account_is_disabled(self):
        self.user.is_active = False
        self.user.save()
        response = self.client.post(self.url, {"identifier": "08012345678", "password": "nope"}, format="json")
        self.assertEqual(response.status_code, 401)

    # Verify that missing fields.
    def test_missing_fields(self):
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, 400)

    # Verify that stale token in header does not block login.
    def test_stale_token_in_header_does_not_block_login(self):
        self.auth("stale.token.value")
        response = self.client.post(self.url, {"identifier": "08012345678", "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 200)

    # Verify that login is rate limited.
    def test_login_is_rate_limited(self):
        with patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"login": "3/min"}):
            cache.clear()
            statuses = [
                self.client.post(
                    self.url,
                    {"identifier": "08012345678", "password": "bad"},
                    format="json",
                ).status_code
                for _ in range(4)
            ]
        self.assertEqual(statuses[-1], status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(statuses[0], 401)

    # Verify that django authenticate backend works for the admin login.
    def test_django_authenticate_backend_works_for_the_admin_login(self):
        self.assertEqual(authenticate(username="08012345678", password=PASSWORD), self.user)
        self.assertEqual(authenticate(username="ada@example.com", password=PASSWORD), self.user)
        self.assertEqual(authenticate(username=self.user.user_id, password=PASSWORD), self.user)
        self.assertIsNone(authenticate(username="08012345678", password="wrong"))


# Regression checks for TokenTests using isolated test fixtures.
class TokenTests(BaseAPITest):
    # Prepare a fresh client, account, or isolated storage for each test.
    def setUp(self):
        super().setUp()
        self.user = make_user()
        login = self.client.post("/api/v1/auth/login/", {"identifier": "08012345678", "password": PASSWORD}, format="json")
        self.access, self.refresh = login.data["access"], login.data["refresh"]

    # Verify that protected endpoint requires a token.
    def test_protected_endpoint_requires_a_token(self):
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)

    # Verify that refresh returns new tokens and old refresh stops working.
    def test_refresh_returns_new_tokens_and_old_refresh_stops_working(self):
        first = self.client.post("/api/v1/auth/token/refresh/", {"refresh": self.refresh}, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertIn("access", first.data)
        self.assertIn("refresh", first.data)
        self.assertNotEqual(first.data["refresh"], self.refresh)
        reuse = self.client.post("/api/v1/auth/token/refresh/", {"refresh": self.refresh}, format="json")
        self.assertEqual(reuse.status_code, 401)

    # Verify that refresh refused for deactivated user.
    def test_refresh_refused_for_deactivated_user(self):
        self.user.is_active = False
        self.user.save()
        response = self.client.post("/api/v1/auth/token/refresh/", {"refresh": self.refresh}, format="json")
        self.assertEqual(response.status_code, 401)

    # Verify that refresh with garbage token.
    def test_refresh_with_garbage_token(self):
        response = self.client.post("/api/v1/auth/token/refresh/", {"refresh": "garbage"}, format="json")
        self.assertEqual(response.status_code, 401)

    # Verify that logout blacklists refresh token.
    def test_logout_blacklists_refresh_token(self):
        response = self.client.post("/api/v1/auth/logout/", {"refresh": self.refresh}, format="json")
        self.assertEqual(response.status_code, 200)
        after = self.client.post("/api/v1/auth/token/refresh/", {"refresh": self.refresh}, format="json")
        self.assertEqual(after.status_code, 401)

    # Verify that logout works without an access token and is repeatable.
    def test_logout_works_without_an_access_token_and_is_repeatable(self):
        self.client.credentials()  # no Authorization header
        self.assertEqual(self.client.post("/api/v1/auth/logout/", {"refresh": self.refresh}, format="json").status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/logout/", {"refresh": self.refresh}, format="json").status_code, 200)

    # Verify that logout with invalid token is harmless and missing token is a 400.
    def test_logout_with_invalid_token_is_harmless_and_missing_token_is_a_400(self):
        self.assertEqual(self.client.post("/api/v1/auth/logout/", {"refresh": "junk"}, format="json").status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/logout/", {}, format="json").status_code, 400)


# Regression checks for ProfileTests using isolated test fixtures.
class ProfileTests(BaseAPITest):
    # Prepare a fresh client, account, or isolated storage for each test.
    def setUp(self):
        super().setUp()
        self.user = make_user()
        login = self.client.post("/api/v1/auth/login/", {"identifier": "08012345678", "password": PASSWORD}, format="json")
        self.auth(login.data["access"])

    # Verify that get me.
    def test_get_me(self):
        response = self.client.get("/api/v1/auth/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["phone_number"], "+2348012345678")
        self.assertEqual(response.data["full_name"], "Ada Obi")
        self.assertFalse(response.data["is_staff"])

    # Verify that patch updates name and email.
    def test_patch_updates_name_and_email(self):
        response = self.client.patch("/api/v1/auth/me/", {"first_name": "Adaeze", "email": "NEW@Example.com"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Adaeze")
        self.assertEqual(self.user.email, "new@example.com")

    # Verify that patch cannot change phone or privileges.
    def test_patch_cannot_change_phone_or_privileges(self):
        self.client.patch("/api/v1/auth/me/", {"phone_number": "08000000001", "is_staff": True, "is_superuser": True},
                          format="json")
        self.user.refresh_from_db()
        self.assertEqual(self.user.phone_number, "+2348012345678")
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)

    # Verify that patch rejects an email used by someone else.
    def test_patch_rejects_an_email_used_by_someone_else(self):
        make_user(phone="08055555555", email="taken@example.com")
        response = self.client.patch("/api/v1/auth/me/", {"email": "taken@example.com"}, format="json")
        self.assertEqual(response.status_code, 400)

    # Verify that patch rejects empty email.
    def test_patch_rejects_empty_email(self):
        response = self.client.patch("/api/v1/auth/me/", {"email": ""}, format="json")
        self.assertEqual(response.status_code, 400)

    # Verify that keeping your own email is fine.
    def test_keeping_your_own_email_is_fine(self):
        response = self.client.patch("/api/v1/auth/me/", {"email": "ada@example.com"}, format="json")
        self.assertEqual(response.status_code, 200)


# Regression checks for ChangePasswordTests using isolated test fixtures.
class ChangePasswordTests(BaseAPITest):
    url = "/api/v1/auth/password/change/"
    NEW = "An0ther-Strong-Pass"

    # Prepare a fresh client, account, or isolated storage for each test.
    def setUp(self):
        super().setUp()
        self.user = make_user()
        login = self.client.post("/api/v1/auth/login/", {"identifier": "08012345678", "password": PASSWORD}, format="json")
        self.access, self.refresh = login.data["access"], login.data["refresh"]
        self.auth(self.access)

    # Build a valid password-change payload with optional test overrides.
    def body(self, **over):
        return {"old_password": PASSWORD, "new_password": self.NEW, "new_password_confirm": self.NEW, **over}

    # Verify that requires login.
    def test_requires_login(self):
        self.client.credentials()
        self.assertEqual(self.client.post(self.url, self.body(), format="json").status_code, 401)

    # Verify that wrong old password is a 400 not a 401.
    def test_wrong_old_password_is_a_400_not_a_401(self):
        response = self.client.post(self.url, self.body(old_password="wrong"), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("old_password", response.data)

    # Verify that mismatch and weak passwords are rejected.
    def test_mismatch_and_weak_passwords_are_rejected(self):
        self.assertEqual(self.client.post(self.url, self.body(new_password_confirm="x"), format="json").status_code, 400)
        weak = self.client.post(self.url, self.body(new_password="12345678", new_password_confirm="12345678"), format="json")
        self.assertEqual(weak.status_code, 400)

    # Verify that success changes password revokes old sessions and returns new tokens.
    def test_success_changes_password_revokes_old_sessions_and_returns_new_tokens(self):
        response = self.client.post(self.url, self.body(), format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

        self.client.credentials()
        old_login = self.client.post("/api/v1/auth/login/", {"identifier": "08012345678", "password": PASSWORD}, format="json")
        self.assertEqual(old_login.status_code, 401)
        new_login = self.client.post("/api/v1/auth/login/", {"identifier": "08012345678", "password": self.NEW}, format="json")
        self.assertEqual(new_login.status_code, 200)

        old_refresh = self.client.post("/api/v1/auth/token/refresh/", {"refresh": self.refresh}, format="json")
        self.assertEqual(old_refresh.status_code, 401)
        new_refresh = self.client.post("/api/v1/auth/token/refresh/", {"refresh": response.data["refresh"]}, format="json")
        self.assertEqual(new_refresh.status_code, 200)


class RoleAuthenticationTests(BaseAPITest):
    def setUp(self):
        super().setUp()
        self.user = make_user()
        self.admin = User.objects.create_user(
            email="admin@example.com",
            password=PASSWORD,
            first_name="A",
            last_name="Admin",
            role=User.Role.ADMIN,
            email_verified=True,
        )
        self.super_admin = User.objects.create_superuser(
            email="root@example.com",
            password=PASSWORD,
            first_name="Super",
            last_name="Admin",
            email_verified=True,
        )

    # Verify that role specific login endpoints reject the wrong role.
    def test_role_specific_login_endpoints_reject_the_wrong_role(self):
        for path, account, expected in (
            ("/api/v1/auth/admin/login/", self.admin, User.Role.ADMIN),
            ("/api/v1/auth/super-admin/login/", self.super_admin, User.Role.SUPER_ADMIN),
        ):
            response = self.client.post(
                path,
                {"identifier": account.email, "password": PASSWORD},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["user"]["role"], expected)

        rejected = self.client.post(
            "/api/v1/auth/admin/login/",
            {"identifier": self.user.email, "password": PASSWORD},
            format="json",
        )
        self.assertEqual(rejected.status_code, 401)

    # Verify that shared login endpoint accepts all roles and returns backend role.
    def test_shared_login_endpoint_accepts_all_roles_and_returns_backend_role(self):
        for account, expected_role in (
            (self.user, User.Role.USER),
            (self.admin, User.Role.ADMIN),
            (self.super_admin, User.Role.SUPER_ADMIN),
        ):
            response = self.client.post(
                "/api/v1/auth/login/",
                {"identifier": account.email, "password": PASSWORD},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["user"]["role"], expected_role)

    # Verify that super admin can create assign and delete only unassigned custom roles.
    def test_super_admin_can_create_assign_and_delete_only_unassigned_custom_roles(self):
        self.client.force_authenticate(user=self.super_admin)
        role_response = self.client.post(
            "/api/v1/auth/roles/",
            {
                "name": "Support Viewer",
                "description": "May view registered users.",
                "permissions": ["users.view"],
            },
            format="json",
        )
        self.assertEqual(role_response.status_code, status.HTTP_201_CREATED, role_response.data)
        role_id = role_response.data["id"]
        self.assertEqual(role_response.data["key"], "support-viewer")

        catalog = self.client.get("/api/v1/auth/roles/")
        self.assertEqual(catalog.status_code, status.HTTP_200_OK)
        role_keys = {item["key"] for item in catalog.data["roles"]}
        self.assertTrue({"USER", "ADMIN", "SUPER_ADMIN", "support-viewer"}.issubset(role_keys))
        self.assertIn("users.view", {item["code"] for item in catalog.data["available_permissions"]})

        assignment = self.client.patch(
            f"/api/v1/auth/users/{self.user.id}/access-roles/",
            {"role_ids": [role_id]},
            format="json",
        )
        self.assertEqual(assignment.status_code, status.HTTP_200_OK, assignment.data)
        self.assertEqual(assignment.data["custom_roles"][0]["key"], "support-viewer")

        admin_assignment = self.client.patch(
            f"/api/v1/auth/users/{self.admin.id}/access-roles/",
            {"role_ids": [role_id]},
            format="json",
        )
        self.assertEqual(admin_assignment.status_code, status.HTTP_200_OK, admin_assignment.data)

        in_use_delete = self.client.delete(f"/api/v1/auth/roles/{role_id}/")
        self.assertEqual(in_use_delete.status_code, 409)

        self.client.force_authenticate(user=self.user)
        user_list = self.client.get("/api/v1/auth/users/")
        self.assertEqual(user_list.status_code, status.HTTP_200_OK)
        target = make_user(
            email="target-user@example.com",
            phone="08013334455",
        )
        forbidden_status_change = self.client.patch(
            f"/api/v1/auth/users/{target.id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(forbidden_status_change.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.super_admin)
        manager_role = self.client.post(
            "/api/v1/auth/roles/",
            {
                "name": "User Status Manager",
                "description": "May activate or deactivate normal users.",
                "permissions": ["users.manage_status"],
            },
            format="json",
        )
        self.assertEqual(manager_role.status_code, status.HTTP_201_CREATED, manager_role.data)
        manager = make_user(
            email="manager-user@example.com",
            phone="08013334456",
        )
        manager_assignment = self.client.patch(
            f"/api/v1/auth/users/{manager.id}/access-roles/",
            {"role_ids": [manager_role.data["id"]]},
            format="json",
        )
        self.assertEqual(manager_assignment.status_code, status.HTTP_200_OK)

        self.client.force_authenticate(user=manager)
        allowed_status_change = self.client.patch(
            f"/api/v1/auth/users/{target.id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(allowed_status_change.status_code, status.HTTP_200_OK)

        self.client.force_authenticate(user=self.super_admin)
        unassign = self.client.patch(
            f"/api/v1/auth/users/{self.user.id}/access-roles/",
            {"role_ids": []},
            format="json",
        )
        self.assertEqual(unassign.status_code, status.HTTP_200_OK, unassign.data)
        unassign_admin = self.client.patch(
            f"/api/v1/auth/users/{self.admin.id}/access-roles/",
            {"role_ids": []},
            format="json",
        )
        self.assertEqual(unassign_admin.status_code, status.HTTP_200_OK)
        deleted = self.client.delete(f"/api/v1/auth/roles/{role_id}/")
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)
        unassign_manager = self.client.patch(
            f"/api/v1/auth/users/{manager.id}/access-roles/",
            {"role_ids": []},
            format="json",
        )
        self.assertEqual(unassign_manager.status_code, status.HTTP_200_OK)
        delete_manager_role = self.client.delete(
            f"/api/v1/auth/roles/{manager_role.data['id']}/"
        )
        self.assertEqual(delete_manager_role.status_code, status.HTTP_204_NO_CONTENT)

    # Verify that custom role permissions are validated and super admin only.
    def test_custom_role_permissions_are_validated_and_super_admin_only(self):
        self.client.force_authenticate(user=self.admin)
        forbidden = self.client.post(
            "/api/v1/auth/roles/",
            {"name": "Support", "permissions": ["users.view"]},
            format="json",
        )
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.get("/api/v1/auth/permissions/").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.client.force_authenticate(user=self.super_admin)
        invalid_permission = self.client.post(
            "/api/v1/auth/roles/",
            {"name": "Support", "permissions": ["admins.create"]},
            format="json",
        )
        self.assertEqual(invalid_permission.status_code, status.HTTP_400_BAD_REQUEST)

    # Verify that seeded roles are protected and future permissions are not assignable.
    def test_seeded_roles_are_protected_and_future_permissions_are_not_assignable(self):
        self.client.force_authenticate(user=self.super_admin)
        catalog = self.client.get("/api/v1/auth/roles/")
        self.assertEqual(catalog.status_code, status.HTTP_200_OK)
        roles = {role["key"]: role for role in catalog.data["roles"]}
        self.assertEqual(len(roles), 25)
        self.assertEqual(roles["buyer"]["category"], "MARKETPLACE")
        self.assertEqual(roles["property-manager"]["category"], "OPERATIONAL")
        self.assertEqual(set(roles["property-manager"]["permissions"]), {
            "properties.view", "properties.approve", "properties.reject", "properties.archive",
        })
        self.assertTrue(roles["property-manager"]["is_system"])

        property_permission = next(
            permission
            for permission in catalog.data["available_permissions"]
            if permission["code"] == "properties.delete"
        )
        self.assertFalse(property_permission["assignable"])
        self.assertFalse(property_permission["is_active"])
        implemented = next(p for p in catalog.data["available_permissions"] if p["code"] == "properties.approve")
        self.assertTrue(implemented["assignable"])
        self.assertTrue(implemented["is_active"])

        protected_role_id = roles["property-manager"]["id"]
        denied_update = self.client.patch(
            f"/api/v1/auth/roles/{protected_role_id}/",
            {"description": "Changed"},
            format="json",
        )
        self.assertEqual(denied_update.status_code, status.HTTP_403_FORBIDDEN)
        denied_delete = self.client.delete(f"/api/v1/auth/roles/{protected_role_id}/")
        self.assertEqual(denied_delete.status_code, status.HTTP_403_FORBIDDEN)

    # Verify that role categories limit assignment and history survives deletion.
    def test_role_categories_limit_assignment_and_history_survives_deletion(self):
        self.client.force_authenticate(user=self.super_admin)
        privilege_mismatch = self.client.post(
            "/api/v1/auth/roles/",
            {
                "name": "Marketplace Admin",
                "category": "MARKETPLACE",
                "permissions": ["users.view"],
            },
            format="json",
        )
        self.assertEqual(privilege_mismatch.status_code, status.HTTP_400_BAD_REQUEST)

        marketplace_role = self.client.post(
            "/api/v1/auth/roles/",
            {
                "name": "Buyer Persona",
                "category": "MARKETPLACE",
                "permissions": [],
            },
            format="json",
        )
        self.assertEqual(marketplace_role.status_code, status.HTTP_201_CREATED)
        role_id = marketplace_role.data["id"]

        assigned = self.client.patch(
            f"/api/v1/auth/users/{self.user.id}/access-roles/",
            {"role_ids": [role_id]},
            format="json",
        )
        self.assertEqual(assigned.status_code, status.HTTP_200_OK, assigned.data)
        self.assertEqual(assigned.data["custom_roles"][0]["category"], "MARKETPLACE")

        incompatible = self.client.patch(
            f"/api/v1/auth/users/{self.admin.id}/access-roles/",
            {"role_ids": [role_id]},
            format="json",
        )
        self.assertEqual(incompatible.status_code, status.HTTP_400_BAD_REQUEST)

        revoke = self.client.patch(
            f"/api/v1/auth/users/{self.user.id}/access-roles/",
            {"role_ids": []},
            format="json",
        )
        self.assertEqual(revoke.status_code, status.HTTP_200_OK)
        deleted = self.client.delete(f"/api/v1/auth/roles/{role_id}/")
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)

        history = self.client.get("/api/v1/auth/role-assignments/history/")
        role_events = [event for event in history.data if event["role_key"] == "buyer-persona"]
        self.assertEqual([event["action"] for event in role_events], ["REVOKED", "ASSIGNED"])
        self.assertTrue(all(event["role_name"] == "Buyer Persona" for event in role_events))

    # Verify that operational role does not inherit builtin admin user permissions.
    def test_operational_role_does_not_inherit_builtin_admin_user_permissions(self):
        self.client.force_authenticate(user=self.super_admin)
        operational_role = CustomAccountRole.objects.get(key="property-manager")
        assignment = self.client.patch(
            f"/api/v1/auth/users/{self.admin.id}/access-roles/",
            {"role_ids": [str(operational_role.id)]},
            format="json",
        )
        self.assertEqual(assignment.status_code, status.HTTP_200_OK, assignment.data)

        self.client.force_authenticate(user=self.admin)
        self.assertEqual(
            self.client.get("/api/v1/auth/users/").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/v1/auth/users/{self.user.id}/",
                {"is_active": False},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    # Verify that custom role can be updated and inactive roles cannot be assigned.
    def test_custom_role_can_be_updated_and_inactive_roles_cannot_be_assigned(self):
        self.client.force_authenticate(user=self.super_admin)
        role = self.client.post(
            "/api/v1/auth/roles/",
            {"name": "Temporary Viewer", "permissions": ["users.view"]},
            format="json",
        )
        self.assertEqual(role.status_code, status.HTTP_201_CREATED)
        role_id = role.data["id"]

        updated = self.client.patch(
            f"/api/v1/auth/roles/{role_id}/",
            {"description": "Updated description", "permissions": [], "is_active": False},
            format="json",
        )
        self.assertEqual(updated.status_code, status.HTTP_200_OK, updated.data)
        self.assertFalse(updated.data["is_active"])
        self.assertEqual(updated.data["permissions"], [])

        assignment = self.client.patch(
            f"/api/v1/auth/users/{self.user.id}/access-roles/",
            {"role_ids": [role_id]},
            format="json",
        )
        self.assertEqual(assignment.status_code, status.HTTP_400_BAD_REQUEST)

        reactivated = self.client.patch(
            f"/api/v1/auth/roles/{role_id}/",
            {"is_active": True},
            format="json",
        )
        self.assertEqual(reactivated.status_code, status.HTTP_200_OK)
        self.assertTrue(reactivated.data["is_active"])

    # Verify that public registration cannot select role or user id.
    def test_public_registration_cannot_select_role_or_user_id(self):
        payload = {
            **RegisterTests.payload,
            "email": "new-user@example.com",
            "phone_number": "08013334444",
            "role": User.Role.SUPER_ADMIN,
            "user_id": "HML-SAD-000001",
            "is_staff": True,
        }
        response = self.client.post(
            "/api/v1/auth/register/",
            payload,
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        created = User.objects.get(email="new-user@example.com")
        self.assertEqual(created.role, User.Role.USER)
        self.assertNotEqual(created.user_id, "HML-SAD-000001")
        self.assertFalse(created.is_staff)

    # Verify that role sequences are unique and have role prefixes.
    def test_role_sequences_are_unique_and_have_role_prefixes(self):
        self.assertEqual(self.user.user_id, "HML-USR-000001")
        self.assertEqual(self.admin.user_id, "HML-ADM-000001")
        self.assertEqual(self.super_admin.user_id, "HML-SAD-000001")
        another_admin = User.objects.create_user(
            email="admin2@example.com",
            password=PASSWORD,
            first_name="Another",
            last_name="Admin",
            role=User.Role.ADMIN,
        )
        self.assertEqual(another_admin.user_id, "HML-ADM-000002")

    # Verify that only super admin can create admin accounts.
    def test_only_super_admin_can_create_admin_accounts(self):
        admin_access = services.issue_tokens_for_user(self.admin)["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {admin_access}")
        payload = {
            "first_name": "New",
            "last_name": "Admin",
            "email": "new-admin@example.com",
            "password": "SecureAdminPass8!",
        }
        denied = self.client.post("/api/v1/auth/admins/", payload, format="json")
        self.assertEqual(denied.status_code, 403)

        super_access = services.issue_tokens_for_user(self.super_admin)["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {super_access}")
        created = self.client.post("/api/v1/auth/admins/", payload, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["role"], User.Role.ADMIN)
        self.assertTrue(
            SecurityAuditEvent.objects.filter(
                action="administrative_account_created",
                target_user_id=created.data["user_id"],
            ).exists()
        )

    # Verify that only super admin can promote a user.
    def test_only_super_admin_can_promote_a_user(self):
        admin_access = services.issue_tokens_for_user(self.admin)["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {admin_access}")

        response = self.client.patch(
            f"/api/v1/auth/users/{self.user.id}/role/",
            {"role": User.Role.ADMIN},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertEqual(self.user.role, User.Role.USER)

    # Verify that super admin can promote users and old sessions are revoked.
    def test_super_admin_can_promote_users_and_old_sessions_are_revoked(self):
        old_access = services.issue_tokens_for_user(self.user)["access"]
        super_access = services.issue_tokens_for_user(self.super_admin)["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {super_access}")

        promoted_admin = self.client.patch(
            f"/api/v1/auth/users/{self.user.id}/role/",
            {"role": User.Role.ADMIN},
            format="json",
        )
        self.assertEqual(promoted_admin.status_code, 200, promoted_admin.data)
        self.assertEqual(promoted_admin.data["role"], User.Role.ADMIN)
        self.assertTrue(promoted_admin.data["is_staff"])
        self.assertTrue(
            SecurityAuditEvent.objects.filter(
                action="account_role_changed",
                target_user_id=self.user.user_id,
                details={"from": User.Role.USER, "to": User.Role.ADMIN},
            ).exists()
        )

        another_user = make_user(
            phone="08019998888",
            email="another-user@example.com",
        )
        promoted_super_admin = self.client.patch(
            f"/api/v1/auth/users/{another_user.id}/role/",
            {"role": User.Role.SUPER_ADMIN},
            format="json",
        )
        self.assertEqual(promoted_super_admin.status_code, 200, promoted_super_admin.data)
        self.assertEqual(promoted_super_admin.data["role"], User.Role.SUPER_ADMIN)
        another_user.refresh_from_db()
        self.assertTrue(another_user.is_superuser)

        admin_list = self.client.get("/api/v1/auth/admins/")
        super_admin_list = self.client.get("/api/v1/auth/super-admins/")
        self.assertIn(self.user.user_id, [item["user_id"] for item in admin_list.data])
        self.assertIn(
            another_user.user_id,
            [item["user_id"] for item in super_admin_list.data],
        )

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {old_access}")
        old_session = self.client.get("/api/v1/auth/me/")
        self.assertEqual(old_session.status_code, 401)

    # Verify that cookie login uses http only cookie and requires csrf.
    @override_settings(CSRF_TRUSTED_ORIGINS=["http://localhost:5173"])
    def test_cookie_login_uses_http_only_cookie_and_requires_csrf(self):
        client = APIClient(enforce_csrf_checks=True)
        csrf = client.get("/api/v1/auth/csrf/")
        self.assertEqual(csrf.status_code, 200)
        token = csrf.data["csrfToken"]
        response = client.post(
            "/api/v1/auth/login/",
            {"identifier": self.user.email, "password": PASSWORD},
            format="json",
            HTTP_ORIGIN="http://localhost:5173",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("access", response.data)
        self.assertTrue(response.cookies["hl_access"]["httponly"])
        self.assertTrue(response.cookies["hl_refresh"]["httponly"])

        missing_csrf = client.post(
            "/api/v1/auth/login/",
            {"identifier": self.user.email, "password": PASSWORD},
            format="json",
            HTTP_ORIGIN="http://localhost:5173",
        )
        self.assertEqual(missing_csrf.status_code, 403)


class PasswordResetTests(BaseAPITest):
    # Verify that reset link changes password and invalidates old password.
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_reset_link_changes_password_and_invalidates_old_password(self):
        user = make_user()
        request = self.client.post(
            "/api/v1/auth/password/reset/request/",
            {"email": user.email},
            format="json",
        )
        self.assertEqual(request.status_code, 200)
        link = urlparse(next(line for line in mail.outbox[-1].body.splitlines() if line.startswith("http")))
        token_data = parse_qs(link.query)
        reset = self.client.post(
            "/api/v1/auth/password/reset/confirm/",
            {
                "uid": token_data["uid"][0],
                "token": token_data["token"][0],
                "new_password": "A-New-Strong-Pass9",
                "new_password_confirm": "A-New-Strong-Pass9",
            },
            format="json",
        )
        self.assertEqual(reset.status_code, 200, reset.data)
        old_login = self.client.post(
            "/api/v1/auth/login/",
            {"identifier": user.email, "password": PASSWORD},
            format="json",
        )
        new_login = self.client.post(
            "/api/v1/auth/login/",
            {"identifier": user.email, "password": "A-New-Strong-Pass9"},
            format="json",
        )
        self.assertEqual(old_login.status_code, 401)
        self.assertEqual(new_login.status_code, 200)
