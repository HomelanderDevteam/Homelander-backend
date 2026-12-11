from django.test import TestCase

from apps.accounts.models import (
    AgentApplication,
    KYCSubmission,
    OwnerApplication,
    User,
)
from apps.accounts.services import (
    submit_agent_application,
    submit_owner_application,
)
from apps.accounts.exceptions import KYCApprovalRequired, ApplicationAlreadyActive


class ApplicationSubmissionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email_verified=True,
            email="applicant@example.com",
            password="TestPassword123!",
        )

    def approve_user_kyc(self):
        return KYCSubmission.objects.create(
            user=self.user,
            status=KYCSubmission.Status.APPROVED,
        )

    # Verify that agent application requires approved kyc.
    def test_agent_application_requires_approved_kyc(self):
        with self.assertRaises(KYCApprovalRequired):
            submit_agent_application(
                user=self.user,
                experience="Two years of experience",
                application_details="I want to become an agent.",
                country="Nigeria",
                state="Borno",
                postal_code="600001",
            )

    # Verify that owner application requires approved kyc.
    def test_owner_application_requires_approved_kyc(self):
        with self.assertRaises(KYCApprovalRequired):
            submit_owner_application(
                user=self.user,
                application_details="I want to list my property.",
            )

    # Verify that agent application submits with approved kyc.
    def test_agent_application_submits_with_approved_kyc(self):
        self.approve_user_kyc()

        application = submit_agent_application(
            user=self.user,
            experience="Two years of experience",
            application_details="I want to become an agent.",
            country="Nigeria",
            state="Borno",
            postal_code="600001",
        )

        self.assertEqual(application.user, self.user)
        self.assertEqual(application.status, AgentApplication.Status.PENDING)

    # Verify that owner application submits with approved kyc.
    def test_owner_application_submits_with_approved_kyc(self):
        self.approve_user_kyc()

        application = submit_owner_application(
            user=self.user,
            application_details="I want to list my property.",
        )

        self.assertEqual(application.user, self.user)
        self.assertEqual(application.status, OwnerApplication.Status.PENDING)

    # Verify that user cannot submit duplicate active agent application.
    def test_user_cannot_submit_duplicate_active_agent_application(self):
        self.approve_user_kyc()

        submit_agent_application(
            user=self.user,
            experience="Two years",
            application_details="First application",
            country="Nigeria",
            state="Borno",
            postal_code="600001",
        )

        with self.assertRaises(ApplicationAlreadyActive):
            submit_agent_application(
                user=self.user,
                experience="Three years",
                application_details="Second application",
                country="Nigeria",
                state="Borno",
                postal_code="600001",
            )

    # Verify that user cannot submit duplicate active owner application.
    def test_user_cannot_submit_duplicate_active_owner_application(self):
        self.approve_user_kyc()

        submit_owner_application(
            user=self.user,
            application_details="First application",
        )

        with self.assertRaises(ApplicationAlreadyActive):
            submit_owner_application(
                user=self.user,
                application_details="Second application",
            )