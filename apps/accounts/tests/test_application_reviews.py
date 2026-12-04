from django.test import TestCase
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import AgentApplication, OwnerApplication, User
from apps.accounts.exceptions import (
    ApplicationAlreadyReviewed,
    ApplicationNotFound,
)
from apps.accounts.services import (
    review_agent_application,
    review_owner_application,
)


class ApplicationReviewTests(TestCase):
    def setUp(self):
        self.applicant = User.objects.create_user(
            email="applicant@example.com",
            password="TestPassword123!",
        )

        self.reviewer = User.objects.create_user(
            email="admin@example.com",
            password="TestPassword123!",
            is_staff=True,
        )

        self.agent_application = AgentApplication.objects.create(
            user=self.applicant,
            experience="Two years of experience",
            application_details="I want to become an agent.",
            country="Nigeria",
            state="Borno",
            postal_code="600001",
        )

        self.owner_application = OwnerApplication.objects.create(
            user=self.applicant,
            application_details="I want to list my property.",
        )

    def test_admin_can_approve_agent_application(self):
        application = review_agent_application(
            application_id=self.agent_application.id,
            reviewer=self.reviewer,
            decision="APPROVED",
        )

        self.assertEqual(application.status, AgentApplication.Status.APPROVED)
        self.assertEqual(application.reviewed_by, self.reviewer)
        self.assertIsNotNone(application.reviewed_at)

    def test_admin_can_approve_owner_application(self):
        application = review_owner_application(
            application_id=self.owner_application.id,
            reviewer=self.reviewer,
            decision="APPROVED",
        )

        self.assertEqual(application.status, OwnerApplication.Status.APPROVED)
        self.assertEqual(application.reviewed_by, self.reviewer)
        self.assertIsNotNone(application.reviewed_at)

    def test_admin_can_reject_agent_application(self):
        application = review_agent_application(
            application_id=self.agent_application.id,
            reviewer=self.reviewer,
            decision="REJECTED",
            rejection_reason="Insufficient experience.",
        )

        self.assertEqual(application.status, AgentApplication.Status.REJECTED)
        self.assertEqual(application.rejection_reason, "Insufficient experience.")
        self.assertEqual(application.reviewed_by, self.reviewer)
        self.assertIsNotNone(application.reviewed_at)

    def test_admin_can_reject_owner_application(self):
        application = review_owner_application(
            application_id=self.owner_application.id,
            reviewer=self.reviewer,
            decision="REJECTED",
            rejection_reason="Insufficient property documentation.",
        )

        self.assertEqual(application.status, OwnerApplication.Status.REJECTED)
        self.assertEqual(
            application.rejection_reason,
            "Insufficient property documentation.",
        )
        self.assertEqual(application.reviewed_by, self.reviewer)
        self.assertIsNotNone(application.reviewed_at)

    def test_agent_rejection_requires_reason(self):


        with self.assertRaises(ValidationError):
            review_agent_application(
                application_id=self.agent_application.id,
                reviewer=self.reviewer,
                decision="REJECTED",
            )

    def test_owner_rejection_requires_reason(self):


        with self.assertRaises(ValidationError):
            review_owner_application(
                application_id=self.owner_application.id,
                reviewer=self.reviewer,
                decision="REJECTED",
            )

    def test_user_cannot_review_own_agent_application(self):
        with self.assertRaises(PermissionDenied):
            review_agent_application(
                application_id=self.agent_application.id,
                reviewer=self.applicant,
                decision="APPROVED",
            )

    def test_user_cannot_review_own_owner_application(self):
        with self.assertRaises(PermissionDenied):
            review_owner_application(
                application_id=self.owner_application.id,
                reviewer=self.applicant,
                decision="APPROVED",
            )

    def test_agent_application_cannot_be_reviewed_twice(self):
        review_agent_application(
            application_id=self.agent_application.id,
            reviewer=self.reviewer,
            decision="APPROVED",
        )

        with self.assertRaises(ApplicationAlreadyReviewed):
            review_agent_application(
                application_id=self.agent_application.id,
                reviewer=self.reviewer,
                decision="REJECTED",
                rejection_reason="Changed decision.",
            )

    def test_owner_application_cannot_be_reviewed_twice(self):
        review_owner_application(
            application_id=self.owner_application.id,
            reviewer=self.reviewer,
            decision="APPROVED",
        )

        with self.assertRaises(ApplicationAlreadyReviewed):
            review_owner_application(
                application_id=self.owner_application.id,
                reviewer=self.reviewer,
                decision="REJECTED",
                rejection_reason="Changed decision.",
            )

    def test_review_nonexistent_agent_application(self):
        import uuid

        with self.assertRaises(ApplicationNotFound):
            review_agent_application(
                application_id=uuid.uuid4(),
                reviewer=self.reviewer,
                decision="APPROVED",
            )

    def test_review_nonexistent_owner_application(self):
        import uuid

        with self.assertRaises(ApplicationNotFound):
            review_owner_application(
                application_id=uuid.uuid4(),
                reviewer=self.reviewer,
                decision="APPROVED",
            )