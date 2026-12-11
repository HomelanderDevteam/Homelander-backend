from .application_fixtures import grant_review_permissions
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User, KYCSubmission


class KYCAdminPendingAPITests(APITestCase):

    def setUp(self):
        self.applicant: User = User.objects.create_user(
            email_verified=True,
            email="applicant@example.com",
            password="StrongPass123!",
            first_name="John",
            last_name="Doe",
        )

        self.admin: User = User.objects.create_user(
            email_verified=True,
            email="admin@example.com",
            password="StrongPass123!",
            first_name="Admin",
            last_name="User",
            is_staff=True,
        )

        grant_review_permissions(self.admin)

        self.pending_submission: KYCSubmission = KYCSubmission.objects.create(
            user=self.applicant,
        )

    # Verify that admin can list pending kyc.
    def test_admin_can_list_pending_kyc(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.get(
            "/api/v1/auth/kyc/admin/pending/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(
            str(response.data[0]["id"]),
            str(self.pending_submission.id),
        )

    # Verify that normal user cannot list pending kyc.
    def test_normal_user_cannot_list_pending_kyc(self):
        self.client.force_authenticate(user=self.applicant)

        response = self.client.get(
            "/api/v1/auth/kyc/admin/pending/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    # Verify that unauthenticated user cannot list pending kyc.
    def test_unauthenticated_user_cannot_list_pending_kyc(self):
        response = self.client.get(
            "/api/v1/auth/kyc/admin/pending/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    # Verify that only pending submissions are returned.
    def test_only_pending_submissions_are_returned(self):
        approved_submission = KYCSubmission.objects.create(
            user=User.objects.create_user(
            email_verified=True,
                email="approved@example.com",
                password="StrongPass123!",
                first_name="Jane",
                last_name="Doe",
            )
        )
        approved_submission.status = KYCSubmission.Status.APPROVED
        approved_submission.save()

        rejected_submission = KYCSubmission.objects.create(
            user=User.objects.create_user(
            email_verified=True,
                email="rejected@example.com",
                password="StrongPass123!",
                first_name="Mark",
                last_name="Doe",
            )
        )
        rejected_submission.status = KYCSubmission.Status.REJECTED
        rejected_submission.rejection_reason = "Unclear document."
        rejected_submission.save()

        self.client.force_authenticate(user=self.admin)

        response = self.client.get("/api/v1/auth/kyc/admin/pending/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(
            str(response.data[0]["id"]),
            str(self.pending_submission.id),
        )

    # Verify that pending submissions are ordered oldest first.
    def test_pending_submissions_are_ordered_oldest_first(self):
        second_applicant = User.objects.create_user(
            email_verified=True,
            email="second@example.com",
            password="StrongPass123!",
            first_name="Second",
            last_name="Applicant",
        )

        second_submission = KYCSubmission.objects.create(
            user=second_applicant,
        )

        self.client.force_authenticate(user=self.admin)

        response = self.client.get("/api/v1/auth/kyc/admin/pending/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 2)

        self.assertEqual(
            str(response.data[0]["id"]),
            str(self.pending_submission.id),
        )
        self.assertEqual(
            str(response.data[1]["id"]),
            str(second_submission.id),
        )

    # Verify that admin can approve kyc.
    def test_admin_can_approve_kyc(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            f"/api/v1/auth/kyc/admin/{self.pending_submission.id}/review/",
            {"decision": "APPROVED"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.pending_submission.refresh_from_db()

        self.assertEqual(
            self.pending_submission.status,
            KYCSubmission.Status.APPROVED,
        )
        self.assertEqual(self.pending_submission.reviewed_by, self.admin)
        self.assertIsNotNone(self.pending_submission.reviewed_at)

    # Verify that admin can reject kyc with reason.
    def test_admin_can_reject_kyc_with_reason(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            f"/api/v1/auth/kyc/admin/{self.pending_submission.id}/review/",
            {
                "decision": "REJECTED",
                "rejection_reason": "The identity document is unclear.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.pending_submission.refresh_from_db()

        self.assertEqual(
            self.pending_submission.status,
            KYCSubmission.Status.REJECTED,
        )
        self.assertEqual(
            self.pending_submission.rejection_reason,
            "The identity document is unclear.",
        )
        self.assertEqual(self.pending_submission.reviewed_by, self.admin)

    # Verify that normal user cannot approve kyc.
    def test_normal_user_cannot_approve_kyc(self):
        self.client.force_authenticate(user=self.applicant)

        response = self.client.post(
            f"/api/v1/auth/kyc/admin/{self.pending_submission.id}/review/",
            {"decision": "APPROVED"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    # Verify that admin cannot reject kyc without reason.
    def test_admin_cannot_reject_kyc_without_reason(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            f"/api/v1/auth/kyc/admin/{self.pending_submission.id}/review/",
            {"decision": "REJECTED"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.pending_submission.refresh_from_db()

        self.assertEqual(
            self.pending_submission.status,
            KYCSubmission.Status.PENDING,
        )

    # Verify that admin cannot review kyc twice.
    def test_admin_cannot_review_kyc_twice(self):
        self.client.force_authenticate(user=self.admin)

        first_response = self.client.post(
            f"/api/v1/auth/kyc/admin/{self.pending_submission.id}/review/",
            {"decision": "APPROVED"},
            format="json",
        )

        self.assertEqual(
            first_response.status_code,
            status.HTTP_200_OK,
        )

        second_response = self.client.post(
            f"/api/v1/auth/kyc/admin/{self.pending_submission.id}/review/",
            {
                "decision": "REJECTED",
                "rejection_reason": "Trying to change the decision.",
            },
            format="json",
        )

        self.assertEqual(
            second_response.status_code,
            status.HTTP_409_CONFLICT,
        )