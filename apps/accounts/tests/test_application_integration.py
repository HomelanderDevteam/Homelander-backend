"""End-to-end checks for approval, scoped reviews, private files, and marketplace grants."""
from types import SimpleNamespace

from django.contrib import admin
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings, RequestFactory, Client
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.accounts import services
from apps.accounts.models import (
    AgentApplication, OwnerApplication, KYCSubmission, KYCDocument, User,
    CustomAccountRole, RoleAssignmentHistory, SecurityAuditEvent,
)
from .application_fixtures import grant_review_permissions


class ApplicationIntegrationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.applicant = User.objects.create_user("applicant@example.com", "Original-Test-Password-123", email_verified=True)
        self.root = User.objects.create_superuser("root@example.com", "Root-Test-Password-123", email_verified=True)
        self.staff = User.objects.create_user("reviewer@example.com", role="ADMIN", email_verified=True)
        KYCSubmission.objects.create(user=self.applicant, status="APPROVED")

    def submit(self, kind="agent"):
        # Drive the real service rather than manufacturing an approved application record.
        if kind == "owner":
            return services.submit_owner_application(user=self.applicant, application_details="My property")
        return services.submit_agent_application(user=self.applicant, country="Nigeria", state="Lagos", postal_code="100001")

    def review(self, application, kind="agent", decision="APPROVED", **extra):
        return self.client.post(f"/api/v1/applications/admin/{kind}/{application.pk}/review/",
                                {"decision": decision, **extra}, format="json")

    # Verify that agent approval preserves other roles revokes sessions and records history.
    def test_agent_approval_preserves_other_roles_revokes_sessions_and_records_history(self):
        buyer = CustomAccountRole.objects.get(key="buyer")
        self.applicant.custom_roles.add(buyer)
        tokens = services.issue_tokens_for_user(self.applicant)
        application = self.submit()
        self.client.force_authenticate(self.root)
        response = self.review(application)
        self.assertEqual(response.status_code, 200, response.data)
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.role, "USER")
        self.assertFalse(self.applicant.is_staff)
        self.assertEqual(set(self.applicant.custom_roles.values_list("key", flat=True)), {"buyer", "agent"})
        self.assertEqual(RoleAssignmentHistory.objects.filter(user=self.applicant, role_key="agent", action="ASSIGNED").count(), 1)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="application_reviewed", actor=self.root).exists())
        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + tokens["access"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}).status_code, 401)

    # Verify that owner approval adds property owner role once.
    def test_owner_approval_adds_property_owner_role_once(self):
        application = self.submit("owner")
        self.client.force_authenticate(self.root)
        self.assertEqual(self.review(application, "owner").status_code, 200)
        self.assertEqual(self.review(application, "owner").status_code, 409)
        self.assertTrue(self.applicant.custom_roles.filter(key="property-owner").exists())
        self.assertEqual(RoleAssignmentHistory.objects.filter(user=self.applicant, role_key="property-owner").count(), 1)

    # Verify that rejection grants nothing and allows resubmission.
    def test_rejection_grants_nothing_and_allows_resubmission(self):
        application = self.submit()
        self.client.force_authenticate(self.root)
        self.assertEqual(self.review(application, decision="REJECTED", rejection_reason="Need more experience").status_code, 200)
        self.assertFalse(self.applicant.custom_roles.filter(key="agent").exists())
        self.assertEqual(self.submit().status, "PENDING")

    # Verify that staff flag alone does not authorize review or bypass service checks.
    def test_staff_flag_alone_does_not_authorize_review_or_bypass_service_checks(self):
        application = self.submit()
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.review(application).status_code, 403)
        with self.assertRaises(PermissionDenied):
            services.review_agent_application(application_id=application.pk, reviewer=self.staff, decision="APPROVED")
        self.assertEqual(self.client.get("/api/v1/auth/kyc/admin/pending/").status_code, 403)

    # Verify that agent scope cannot review or list owner records.
    def test_agent_scope_cannot_review_or_list_owner_records(self):
        grant_review_permissions(self.staff, codes=["agents.verify"])
        agent, owner = self.submit(), self.submit("owner")
        self.client.force_authenticate(self.staff)
        listing = self.client.get("/api/v1/applications/admin/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.data["agent_applications"]), 1)
        self.assertEqual(listing.data["owner_applications"], [])
        self.assertEqual(self.client.get("/api/v1/applications/admin/?type=owner").status_code, 403)
        self.assertEqual(self.review(owner, "owner").status_code, 403)
        self.assertEqual(self.review(agent).status_code, 200)

    # Verify that unavailable marketplace role rolls back the decision.
    def test_unavailable_marketplace_role_rolls_back_the_decision(self):
        application = self.submit()
        CustomAccountRole.objects.filter(key="agent").update(is_active=False)
        self.client.force_authenticate(self.root)
        self.assertEqual(self.review(application).status_code, 400)
        application.refresh_from_db()
        self.assertEqual(application.status, "PENDING")
        self.assertIsNone(application.reviewed_by)
        self.assertFalse(RoleAssignmentHistory.objects.filter(user=self.applicant).exists())
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.auth_version, 0)

    # Verify that email change after submission blocks approval.
    def test_email_change_after_submission_blocks_approval(self):
        application = self.submit()
        self.applicant.email = "changed@example.com"
        self.applicant.save()
        self.client.force_authenticate(self.root)
        self.assertEqual(self.review(application).status_code, 403)
        application.refresh_from_db()
        self.assertEqual(application.status, "PENDING")

    # Verify that admin accounts cannot apply for marketplace roles.
    def test_admin_accounts_cannot_apply_for_marketplace_roles(self):
        KYCSubmission.objects.create(user=self.staff, status="APPROVED")
        with self.assertRaises(PermissionDenied):
            services.submit_owner_application(user=self.staff)

    # Verify that django admin approval uses the same grant and scoped permissions.
    def test_django_admin_approval_uses_the_same_grant_and_scoped_permissions(self):
        application = self.submit("owner")
        request = RequestFactory().post("/admin/")
        request.user = self.root
        application.status = "APPROVED"
        model_admin = admin.site._registry[OwnerApplication]
        model_admin.save_model(request, application, SimpleNamespace(changed_data=["status"]), True)
        self.assertTrue(self.applicant.custom_roles.filter(key="property-owner").exists())
        request.user = self.staff
        self.assertFalse(model_admin.has_view_permission(request))

    # Verify that kyc officer cannot review their own identity.
    def test_kyc_officer_cannot_review_their_own_identity(self):
        grant_review_permissions(self.staff, codes=["verification.review"])
        submission = KYCSubmission.objects.create(user=self.staff)
        with self.assertRaises(PermissionDenied):
            services.review_kyc(submission_id=submission.pk, reviewer=self.staff, decision="APPROVED")

    # Verify that django sidebar and kyc page honor scoped role without extra model permissions.
    def test_django_sidebar_and_kyc_page_honor_scoped_role_without_extra_model_permissions(self):
        grant_review_permissions(self.staff, codes=["verification.review"])
        staff_site = Client()
        staff_site.force_login(self.staff)
        self.assertEqual(staff_site.get("/admin/accounts/kycsubmission/").status_code, 200)
        self.assertEqual(staff_site.get("/admin/accounts/agentapplication/").status_code, 403)
        self.assertEqual(staff_site.get("/admin/accounts/ownerapplication/").status_code, 403)

    # Verify that private file download requires identity review scope.
    @override_settings(STORAGES={"default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}})
    def test_private_file_download_requires_identity_review_scope(self):
        submission = self.applicant.kyc_submissions.get()
        document = KYCDocument.objects.create(kyc_submission=submission, document_type="NATIONAL_ID",
                                               document=SimpleUploadedFile("id.pdf", b"private evidence"))
        path = f"/api/v1/auth/kyc/admin/documents/{document.pk}/"
        self.assertEqual(self.client.get(path).status_code, 401)
        self.client.force_authenticate(self.applicant)
        self.assertEqual(self.client.get(path).status_code, 403)
        grant_review_permissions(self.staff, codes=["verification.review"])
        self.client.force_authenticate(self.staff)
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(b"".join(response.streaming_content), b"private evidence")
        response.close()
