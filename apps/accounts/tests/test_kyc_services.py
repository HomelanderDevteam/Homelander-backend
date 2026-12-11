from .application_fixtures import grant_review_permissions
import uuid

from django.test import TestCase
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User, KYCSubmission
from apps.accounts.services import review_kyc
from apps.accounts.exceptions import (
    KYCSubmissionNotFound,
    KYCAlreadyReviewed,
)

class ReviewKYCTests(TestCase):

    def setUp(self):
        self.user: User = User.objects.create_user(
            email_verified=True,
            email="applicant@example.com",
            password="StrongPass123!",
            first_name="John",
            last_name="Doe",
        )

        self.reviewer: User = User.objects.create_user(
            email_verified=True,
            email="admin@example.com",
            password="StrongPass123!",
            first_name="Admin",
            last_name="User",
            is_staff=True,
        )

        grant_review_permissions(self.reviewer)

        self.submission: KYCSubmission = KYCSubmission.objects.create(
            user=self.user,
        )
    # Verify that approve pending kyc.
    def test_approve_pending_kyc(self):
        reviewed_submission = review_kyc(
            submission_id=self.submission.id,
            reviewer=self.reviewer,
            decision=KYCSubmission.Status.APPROVED,
        )

        self.assertEqual(
            reviewed_submission.status,
            KYCSubmission.Status.APPROVED,
        )
        self.assertEqual(reviewed_submission.reviewed_by, self.reviewer)
        self.assertIsNotNone(reviewed_submission.reviewed_at)
        self.assertEqual(reviewed_submission.rejection_reason, "")

    # Verify that reject pending kyc with reason.
    def test_reject_pending_kyc_with_reason(self):
            reviewed_submission = review_kyc(
                submission_id=self.submission.id,
                reviewer=self.reviewer,
                decision=KYCSubmission.Status.REJECTED,
                rejection_reason="The uploaded identity document is unclear.",
            )

            self.assertEqual(
                reviewed_submission.status,
                KYCSubmission.Status.REJECTED,
            )
            self.assertEqual(reviewed_submission.reviewed_by, self.reviewer)
            self.assertIsNotNone(reviewed_submission.reviewed_at)
            self.assertEqual(
                reviewed_submission.rejection_reason,
                "The uploaded identity document is unclear.",
            )

    # Verify that reject kyc without reason fails.
    def test_reject_kyc_without_reason_fails(self):
        with self.assertRaises(ValidationError):
            review_kyc(
                submission_id=self.submission.id,
                reviewer=self.reviewer,
                decision=KYCSubmission.Status.REJECTED,
            )

    # Verify that invalid kyc decision fails.
    def test_invalid_kyc_decision_fails(self):
        with self.assertRaises(ValidationError):
            review_kyc(
                submission_id=self.submission.id,
                reviewer=self.reviewer,
                decision="SUSPENDED",
            )

    # Verify that nonexistent kyc submission fails.
    def test_nonexistent_kyc_submission_fails(self):
        with self.assertRaises(KYCSubmissionNotFound):
            review_kyc(
                submission_id=uuid.uuid4(),
                reviewer=self.reviewer,
                decision=KYCSubmission.Status.APPROVED,
            )

    # Verify that already reviewed kyc cannot be reviewed again.
    def test_already_reviewed_kyc_cannot_be_reviewed_again(self):
        review_kyc(
            submission_id=self.submission.id,
            reviewer=self.reviewer,
            decision=KYCSubmission.Status.APPROVED,
        )

        with self.assertRaises(KYCAlreadyReviewed):
            review_kyc(
                submission_id=self.submission.id,
                reviewer=self.reviewer,
                decision=KYCSubmission.Status.REJECTED,
                rejection_reason="Trying to change the decision.",
            )

    # Verify that approved kyc cannot be rejected.
    def test_approved_kyc_cannot_be_rejected(self):
        review_kyc(
            submission_id=self.submission.id,
            reviewer=self.reviewer,
            decision=KYCSubmission.Status.APPROVED,
        )

        self.submission.refresh_from_db()

        self.assertEqual(
            self.submission.status,
            KYCSubmission.Status.APPROVED,
        )

    # Verify that rejection reason is trimmed.
    def test_rejection_reason_is_trimmed(self):
        reviewed_submission = review_kyc(
            submission_id=self.submission.id,
            reviewer=self.reviewer,
            decision=KYCSubmission.Status.REJECTED,
            rejection_reason="  Document is unclear.  ",
        )

        self.assertEqual(
            reviewed_submission.rejection_reason,
            "Document is unclear.",
        )