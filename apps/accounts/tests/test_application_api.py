
from uuid import uuid4

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.models import (
    AgentApplication,
    KYCSubmission,
    OwnerApplication,
    User,
)


class ApplicationAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.applicant = User.objects.create_user(
            email="applicant@example.com",
            password="TestPassword123!",
        )

        self.other_user = User.objects.create_user(
            email="other@example.com",
            password="TestPassword123!",
        )

        self.admin = User.objects.create_user(
            email="admin@example.com",
            password="TestPassword123!",
            is_staff=True,
        )

        KYCSubmission.objects.create(
            user=self.applicant,
            status=KYCSubmission.Status.APPROVED,
        )

        self.agent_url = "/api/v1/applications/agent/"
        self.owner_url = "/api/v1/applications/owner/"
        self.admin_url = "/api/v1/applications/admin/"

        self.agent_payload = {
            "experience": "Two years of experience",
            "application_details": "I want to become an agent.",
            "country": "Nigeria",
            "state": "Borno",
            "postal_code": "600001",
        }

        self.owner_payload = {
            "application_details": "I want to list my property.",
        }

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    # --------------------------------------------------
    # Authentication
    # --------------------------------------------------

    def test_agent_endpoint_requires_authentication(self):
        response = self.client.post(
            self.agent_url,
            self.agent_payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_owner_endpoint_requires_authentication(self):
        response = self.client.post(
            self.owner_url,
            self.owner_payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    # --------------------------------------------------
    # Agent application submission
    # --------------------------------------------------

    def test_user_can_submit_agent_application(self):
        self.authenticate(self.applicant)

        response = self.client.post(
            self.agent_url,
            self.agent_payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], "PENDING")

        self.assertTrue(
            AgentApplication.objects.filter(
                user=self.applicant,
                status=AgentApplication.Status.PENDING,
            ).exists()
        )

    def test_agent_submission_requires_approved_kyc(self):
        user = self.other_user
        self.authenticate(user)

        response = self.client.post(
            self.agent_url,
            self.agent_payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_agent_submission_rejects_duplicate_active_application(self):
        self.authenticate(self.applicant)

        self.client.post(
            self.agent_url,
            self.agent_payload,
            format="json",
        )

        response = self.client.post(
            self.agent_url,
            self.agent_payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)

    def test_agent_submission_requires_required_fields(self):
        self.authenticate(self.applicant)

        response = self.client.post(
            self.agent_url,
            {
                "experience": "Two years",
                "application_details": "I want to become an agent.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    # --------------------------------------------------
    # Owner application submission
    # --------------------------------------------------

    def test_user_can_submit_owner_application(self):
        self.authenticate(self.applicant)

        response = self.client.post(
            self.owner_url,
            self.owner_payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], "PENDING")

        self.assertTrue(
            OwnerApplication.objects.filter(
                user=self.applicant,
                status=OwnerApplication.Status.PENDING,
            ).exists()
        )

    def test_owner_submission_requires_approved_kyc(self):
        self.authenticate(self.other_user)

        response = self.client.post(
            self.owner_url,
            self.owner_payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_owner_submission_rejects_duplicate_active_application(self):
        self.authenticate(self.applicant)

        self.client.post(
            self.owner_url,
            self.owner_payload,
            format="json",
        )

        response = self.client.post(
            self.owner_url,
            self.owner_payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)

    # --------------------------------------------------
    # User application retrieval
    # --------------------------------------------------

    def test_user_can_retrieve_own_agent_applications(self):
        application = AgentApplication.objects.create(
            user=self.applicant,
            **self.agent_payload,
        )

        self.authenticate(self.applicant)

        response = self.client.get(self.agent_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(str(response.data[0]["id"]), str(application.id))

    def test_user_cannot_retrieve_another_users_agent_applications(self):
        AgentApplication.objects.create(
            user=self.other_user,
            **self.agent_payload,
        )

        self.authenticate(self.applicant)

        response = self.client.get(self.agent_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 0)

    def test_user_can_retrieve_own_owner_applications(self):
        application = OwnerApplication.objects.create(
            user=self.applicant,
            **self.owner_payload,
        )

        self.authenticate(self.applicant)

        response = self.client.get(self.owner_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(str(response.data[0]["id"]), str(application.id))

    def test_user_cannot_retrieve_another_users_owner_applications(self):
        OwnerApplication.objects.create(
            user=self.other_user,
            **self.owner_payload,
        )

        self.authenticate(self.applicant)

        response = self.client.get(self.owner_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 0)

    # --------------------------------------------------
    # Admin application listing
    # --------------------------------------------------

    def test_non_admin_cannot_list_applications(self):
        self.authenticate(self.applicant)

        response = self.client.get(self.admin_url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_list_agent_and_owner_applications(self):
        AgentApplication.objects.create(
            user=self.applicant,
            **self.agent_payload,
        )

        OwnerApplication.objects.create(
            user=self.applicant,
            **self.owner_payload,
        )

        self.authenticate(self.admin)

        response = self.client.get(self.admin_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("agent_applications", response.data)
        self.assertIn("owner_applications", response.data)
        self.assertEqual(len(response.data["agent_applications"]), 1)
        self.assertEqual(len(response.data["owner_applications"]), 1)

    def test_admin_can_filter_agent_applications(self):
        AgentApplication.objects.create(
            user=self.applicant,
            **self.agent_payload,
        )

        self.authenticate(self.admin)

        response = self.client.get(
            self.admin_url,
            {"type": "agent"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_admin_can_filter_owner_applications(self):
        OwnerApplication.objects.create(
            user=self.applicant,
            **self.owner_payload,
        )

        self.authenticate(self.admin)

        response = self.client.get(
            self.admin_url,
            {"type": "owner"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_admin_cannot_use_invalid_application_type(self):
        self.authenticate(self.admin)

        response = self.client.get(
            self.admin_url,
            {"type": "invalid"},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_can_filter_by_application_status(self):
        AgentApplication.objects.create(
            user=self.applicant,
            **self.agent_payload,
        )

        self.authenticate(self.admin)

        response = self.client.get(
            self.admin_url,
            {"status": "PENDING"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["agent_applications"]), 1)

    def test_admin_cannot_filter_by_invalid_status(self):
        self.authenticate(self.admin)

        response = self.client.get(
            self.admin_url,
            {"status": "INVALID"},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    # --------------------------------------------------
    # Admin application review
    # --------------------------------------------------

    def test_non_admin_cannot_review_application(self):
        application = AgentApplication.objects.create(
            user=self.applicant,
            **self.agent_payload,
        )

        self.authenticate(self.applicant)

        response = self.client.post(
            f"{self.admin_url}agent/{application.id}/review/",
            {"decision": "APPROVED"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_approve_agent_application(self):
        application = AgentApplication.objects.create(
            user=self.applicant,
            **self.agent_payload,
        )

        self.authenticate(self.admin)

        response = self.client.post(
            f"{self.admin_url}agent/{application.id}/review/",
            {"decision": "APPROVED"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "APPROVED")

        application.refresh_from_db()
        self.assertEqual(application.reviewed_by, self.admin)
        self.assertIsNotNone(application.reviewed_at)

    def test_admin_can_approve_owner_application(self):
        application = OwnerApplication.objects.create(
            user=self.applicant,
            **self.owner_payload,
        )

        self.authenticate(self.admin)

        response = self.client.post(
            f"{self.admin_url}owner/{application.id}/review/",
            {"decision": "APPROVED"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "APPROVED")

        application.refresh_from_db()
        self.assertEqual(application.reviewed_by, self.admin)
        self.assertIsNotNone(application.reviewed_at)

    def test_admin_can_reject_agent_application_with_reason(self):
        application = AgentApplication.objects.create(
            user=self.applicant,
            **self.agent_payload,
        )

        self.authenticate(self.admin)

        response = self.client.post(
            f"{self.admin_url}agent/{application.id}/review/",
            {
                "decision": "REJECTED",
                "rejection_reason": "Insufficient experience.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "REJECTED")
        self.assertEqual(
            response.data["rejection_reason"],
            "Insufficient experience.",
        )

    def test_admin_can_reject_owner_application_with_reason(self):
        application = OwnerApplication.objects.create(
            user=self.applicant,
            **self.owner_payload,
        )

        self.authenticate(self.admin)

        response = self.client.post(
            f"{self.admin_url}owner/{application.id}/review/",
            {
                "decision": "REJECTED",
                "rejection_reason": "Insufficient property documentation.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "REJECTED")
        self.assertEqual(
            response.data["rejection_reason"],
            "Insufficient property documentation.",
        )

    def test_admin_cannot_reject_application_without_reason(self):
        application = AgentApplication.objects.create(
            user=self.applicant,
            **self.agent_payload,
        )

        self.authenticate(self.admin)

        response = self.client.post(
            f"{self.admin_url}agent/{application.id}/review/",
            {"decision": "REJECTED"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_cannot_review_application_twice(self):
        application = AgentApplication.objects.create(
            user=self.applicant,
            **self.agent_payload,
        )

        self.authenticate(self.admin)

        url = f"{self.admin_url}agent/{application.id}/review/"

        first_response = self.client.post(
            url,
            {"decision": "APPROVED"},
            format="json",
        )

        second_response = self.client.post(
            url,
            {
                "decision": "REJECTED",
                "rejection_reason": "Changed decision.",
            },
            format="json",
        )

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(second_response.status_code, status.HTTP_409_CONFLICT)

    def test_admin_cannot_review_own_application(self):
        staff_applicant = User.objects.create_user(
            email="staffapplicant@example.com",
            password="TestPassword123!",
            is_staff=True,
        )

        application = AgentApplication.objects.create(
            user=staff_applicant,
            **self.agent_payload,
        )

        self.authenticate(staff_applicant)

        response = self.client.post(
            f"{self.admin_url}agent/{application.id}/review/",
            {"decision": "APPROVED"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_review_returns_404_for_nonexistent_application(self):
        self.authenticate(self.admin)

        response = self.client.post(
            f"{self.admin_url}agent/{uuid4()}/review/",
            {"decision": "APPROVED"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_admin_review_rejects_invalid_application_type(self):
        self.authenticate(self.admin)

        response = self.client.post(
            f"{self.admin_url}invalid/{uuid4()}/review/",
            {"decison": "APPROVED"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
