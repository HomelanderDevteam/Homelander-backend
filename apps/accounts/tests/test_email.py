"""Exercise emailed credentials, replay protection, and the KYC verification boundary."""
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework.exceptions import PermissionDenied

from apps.accounts import email_services, services
from apps.accounts.models import User


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class EmailFlowTests(TestCase):
    def setUp(self):
        # Use a fresh throttle cache and mailbox for each independent flow.
        cache.clear()
        self.client = APIClient()
        self.user = User.objects.create_user("ada@example.com", "Original-Password-123")

    def emailed_token(self):
        # Extract exactly the frontend query parameters a browser would receive.
        link = next(line for line in mail.outbox[-1].body.splitlines() if line.startswith("http"))
        return {key: values[0] for key, values in parse_qs(urlsplit(link).query).items()}

    def request_reset(self):
        response = self.client.post("/api/v1/auth/password/reset/", {"email": self.user.email})
        self.assertEqual(response.status_code, 200)
        return self.emailed_token()

    # Verify that registration sends verification and does not trust client flag.
    def test_registration_sends_verification_and_does_not_trust_client_flag(self):
        response = self.client.post("/api/v1/auth/register/", {
            "email": "new@example.com", "first_name": "New", "last_name": "User",
            "password": "Original-Password-123", "password_confirm": "Original-Password-123",
            "email_verified": True,
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(response.data["user"]["email_verified"])
        self.assertEqual(mail.outbox[-1].to, ["new@example.com"])

    # Verify that service rejects unverified kyc and resend requires login.
    def test_service_rejects_unverified_kyc_and_resend_requires_login(self):
        # The rule applies even to callers that bypass the HTTP permission class.
        with self.assertRaises(PermissionDenied):
            services.submit_kyc(user=self.user, documents=[])
        self.assertEqual(self.client.post("/api/v1/auth/email/verification/send/").status_code, 401)

    # Verify that disabled account cannot consume email links.
    def test_disabled_account_cannot_consume_email_links(self):
        payload = self.request_reset()
        self.user.is_active = False
        self.user.save()
        payload.update(new_password="Replacement-Password-456", new_password_confirm="Replacement-Password-456")
        self.assertEqual(self.client.post("/api/v1/auth/password/reset/confirm/", payload).status_code, 400)

    # Verify that verification unlocks kyc and cannot be replayed.
    def test_verification_unlocks_kyc_and_cannot_be_replayed(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get("/api/v1/auth/kyc/").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/auth/kyc/", {}).status_code, 403)
        self.client.post("/api/v1/auth/email/verification/send/")
        payload = self.emailed_token()
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.post("/api/v1/auth/email/verification/confirm/", payload).status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/email/verification/confirm/", payload).status_code, 400)
        self.user.refresh_from_db()
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get("/api/v1/auth/kyc/").status_code, 200)

    # Verify that email change revokes verification and old link.
    def test_email_change_revokes_verification_and_old_link(self):
        email_services.send_verification_email(self.user)
        old_link = self.emailed_token()
        self.user.email_verified = True
        self.user.save()
        services.update_profile(user=self.user, email="changed@example.com")
        self.user.refresh_from_db()
        self.assertFalse(self.user.email_verified)
        self.assertEqual(mail.outbox[-1].to, ["changed@example.com"])
        self.assertEqual(self.client.post("/api/v1/auth/email/verification/confirm/", old_link).status_code, 400)

    # Verify that reset is single use and revokes old access and refresh.
    def test_reset_is_single_use_and_revokes_old_access_and_refresh(self):
        tokens = services.issue_tokens_for_user(self.user)
        payload = self.request_reset()
        payload.update(new_password="Replacement-Password-456", new_password_confirm="Replacement-Password-456")
        response = self.client.post("/api/v1/auth/password/reset/confirm/", payload)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.client.post("/api/v1/auth/password/reset/confirm/", payload).status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Replacement-Password-456"))
        self.assertFalse(self.user.email_verified)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + tokens["access"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}).status_code, 401)

    # Verify that unknown and google only accounts have same reset response.
    def test_unknown_and_google_only_accounts_have_same_reset_response(self):
        known = self.client.post("/api/v1/auth/password/reset/", {"email": self.user.email})
        count = len(mail.outbox)
        unknown = self.client.post("/api/v1/auth/password/reset/", {"email": "unknown@example.com"})
        User.objects.create_user("google@example.com", password=None)
        google = self.client.post("/api/v1/auth/password/reset/", {"email": "google@example.com"})
        self.assertEqual(known.data, unknown.data)
        self.assertEqual(known.data, google.data)
        self.assertEqual(len(mail.outbox), count)

    # Verify that tokens expire and purposes cannot be swapped.
    def test_tokens_expire_and_purposes_cannot_be_swapped(self):
        reset = self.request_reset()
        self.assertEqual(self.client.post("/api/v1/auth/email/verification/confirm/", reset).status_code, 400)
        email_services.send_verification_email(self.user)
        verification = self.emailed_token()
        wrong_purpose = dict(verification, new_password="Replacement-Password-456",
                             new_password_confirm="Replacement-Password-456")
        self.assertEqual(self.client.post("/api/v1/auth/password/reset/confirm/", wrong_purpose).status_code, 400)
        future = email_services.verification_tokens._now() + timedelta(hours=2)
        with patch.object(email_services.verification_tokens, "_now", return_value=future):
            self.assertEqual(self.client.post("/api/v1/auth/email/verification/confirm/", verification).status_code, 400)
        reset.update(new_password="Replacement-Password-456", new_password_confirm="Replacement-Password-456")
        with patch.object(email_services.default_token_generator, "_now", return_value=future):
            self.assertEqual(self.client.post("/api/v1/auth/password/reset/confirm/", reset).status_code, 400)

    # Verify that weak password and bad identifiers do not change account.
    def test_weak_password_and_bad_identifiers_do_not_change_account(self):
        payload = self.request_reset()
        payload.update(new_password="12345678", new_password_confirm="12345678")
        self.assertEqual(self.client.post("/api/v1/auth/password/reset/confirm/", payload).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/auth/email/verification/confirm/", {"uid": "bad", "token": "bad"}).status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Original-Password-123"))

    # Verify that verified google claim marks matching address verified.
    def test_verified_google_claim_marks_matching_address_verified(self):
        claims = {"sub": "google-subject", "email": "google@example.com", "email_verified": True}
        with patch("apps.accounts.services.verify_google_id_token", return_value=claims):
            user, _ = services.google_authenticate(token="test")
            self.assertTrue(user.email_verified)
            services.update_profile(user=user, email="different@example.com")
            # An old Google address cannot reverify or log in to a changed email account.
            with self.assertRaises(PermissionDenied):
                services.google_authenticate(token="test")
