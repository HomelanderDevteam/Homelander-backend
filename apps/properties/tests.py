"""Exercise listing state, ownership, consent, public privacy, and operational role boundaries."""
from decimal import Decimal
from io import BytesIO

from PIL import Image
from django.contrib import admin
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings, RequestFactory
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User, KYCSubmission, CustomAccountRole, AccountPermission, SecurityAuditEvent
from . import services
from .models import PropertyListing, PropertyPhoto, PropertyReview


@override_settings(STORAGES={"default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}})
class PropertyAPITests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.guest = APIClient()
        self.owner = self.marketplace_user("owner@example.com", "property-owner")
        self.other = self.marketplace_user("other@example.com", "property-owner")
        self.agent = self.marketplace_user("agent@example.com", "agent")
        self.staff = User.objects.create_user("staff@example.com", role="ADMIN", email_verified=True)
        self.root = User.objects.create_superuser("root@example.com", email_verified=True)
        self.staff_role = CustomAccountRole.objects.create(name="Test property staff", key="test-property-staff", category="OPERATIONAL")
        self.staff_role.permission_records.set(AccountPermission.objects.filter(code__in=[
            "properties.view", "properties.approve", "properties.reject", "properties.archive",
        ]))
        self.staff.custom_roles.add(self.staff_role)
        self.fields = {"title": "Lagos apartment", "description": "A bright, spacious apartment.",
                       "address": "10 Private Street", "city": "Lagos", "state": "Lagos", "country": "Nigeria",
                       "listing_type": "SALE", "property_type": "APARTMENT", "price": Decimal("25000000.00"),
                       "currency": "NGN", "bedrooms": 3, "bathrooms": 2, "amenities": ["Parking"]}

    def marketplace_user(self, email, role):
        """Use the same system marketplace roles awarded by approved applications."""
        user = User.objects.create_user(email, email_verified=True)
        KYCSubmission.objects.create(user=user, status="APPROVED")
        user.custom_roles.add(CustomAccountRole.objects.get(key=role))
        return user

    def image(self):
        data = BytesIO()
        Image.new("RGB", (8, 8), "red").save(data, format="PNG")
        return SimpleUploadedFile("client-file.png", data.getvalue(), "image/png")

    def draft(self, **changes):
        return services.create_listing(actor=self.owner, fields={**self.fields, **changes})

    def complete(self, **changes):
        listing = self.draft(**changes)
        services.add_photo(actor=self.owner, listing_id=listing.pk, image=self.image())
        return listing

    def publish(self, **changes):
        listing = self.complete(**changes)
        services.submit_listing(actor=self.owner, listing_id=listing.pk)
        return services.review_listing(actor=self.staff, listing_id=listing.pk, decision="APPROVED")

    def act(self, user):
        self.client.force_authenticate(user)

    def url(self, listing, suffix=""):
        return f"/api/v1/properties/my/{listing.pk}/{suffix}"

    def test_owner_creates_a_private_draft_and_public_cannot_guess_its_uuid(self):
        self.act(self.owner)
        response = self.client.post("/api/v1/properties/my/", {"title": "Work in progress", "status": "PUBLISHED"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], "DRAFT")
        self.assertEqual(self.guest.get(f"/api/v1/properties/{response.data['id']}/").status_code, 404)
        self.assertEqual(self.guest.get("/api/v1/properties/").data["count"], 0)

    def test_no_role_no_kyc_inactive_and_unverified_accounts_cannot_create(self):
        plain = User.objects.create_user("plain@example.com", email_verified=True)
        for user in [plain, self.staff]:
            self.act(user)
            self.assertEqual(self.client.post("/api/v1/properties/my/", {"title": "Denied"}).status_code, 403)
        self.owner.kyc_submissions.update(status="REJECTED")
        with self.assertRaises(PermissionDenied):
            services.create_listing(actor=self.owner, fields={"title": "No KYC"})
        self.other.is_active = False
        self.other.save()
        with self.assertRaises(PermissionDenied):
            services.create_listing(actor=self.other, fields={"title": "Inactive"})
        self.agent.email_verified = False
        self.agent.save()
        with self.assertRaises(PermissionDenied):
            services.create_listing(actor=self.agent, fields={"title": "Unverified"})

    def test_private_management_requires_authentication_and_owner_identity(self):
        listing = self.draft()
        self.assertEqual(self.guest.get(self.url(listing)).status_code, 401)
        self.act(self.other)
        self.assertEqual(self.client.get(self.url(listing)).status_code, 404)
        self.assertEqual(self.client.patch(self.url(listing), {"title": "Stolen"}).status_code, 404)
        self.assertEqual(self.client.delete(self.url(listing)).status_code, 404)

    def test_create_for_another_owner_and_internal_status_injection_are_rejected(self):
        self.act(self.owner)
        response = self.client.post("/api/v1/properties/my/", {"title": "Not mine", "owner_id": str(self.other.pk)}, format="json")
        self.assertEqual(response.status_code, 403)
        with self.assertRaises(ValidationError):
            services.create_listing(actor=self.owner, fields={"title": "Bypass", "status": "PUBLISHED"})

    def test_submission_requires_complete_content_and_real_photo(self):
        listing = services.create_listing(actor=self.owner, fields={"title": "Incomplete"})
        self.act(self.owner)
        response = self.client.post(self.url(listing, "submit/"))
        self.assertEqual(response.status_code, 400)
        self.assertIn("photos", response.data)
        self.assertIn("price", response.data)
        self.assertIn("address", response.data)

    def test_sale_and_rent_price_and_billing_validation(self):
        self.act(self.owner)
        for price in ["0", "-1", "NaN"]:
            self.assertEqual(self.client.post("/api/v1/properties/my/", {"title": "Invalid", "price": price}).status_code, 400)
        response = self.client.post("/api/v1/properties/my/", {"title": "Sale", "rent_period": "MONTHLY"})
        self.assertEqual(response.status_code, 400)
        listing = self.complete(listing_type="RENT")
        self.assertEqual(self.client.post(self.url(listing, "submit/")).status_code, 400)
        self.assertEqual(self.client.patch(self.url(listing), {"rent_period": "YEARLY"}).status_code, 200)
        self.assertEqual(self.client.post(self.url(listing, "submit/")).status_code, 200)

    def test_pending_content_and_photos_cannot_change_during_review(self):
        listing = self.complete()
        services.submit_listing(actor=self.owner, listing_id=listing.pk)
        self.act(self.owner)
        self.assertEqual(self.client.patch(self.url(listing), {"price": "100"}).status_code, 409)
        self.assertEqual(self.client.post(self.url(listing, "photos/"), {"image": self.image()}, format="multipart").status_code, 409)

    def test_full_publication_flow_hides_private_fields_and_creates_audit_history(self):
        listing = self.publish()
        response = self.guest.get(f"/api/v1/properties/{listing.pk}/")
        self.assertEqual(response.status_code, 200, response.data)
        for private in ["owner_id", "created_by_id", "address", "reviews", "rejection_reason"]:
            self.assertNotIn(private, response.data)
        self.assertEqual(response.data["price"], "25000000.00")
        self.assertEqual(PropertyReview.objects.filter(listing=listing, decision="PUBLISHED").count(), 1)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="property_reviewed").exists())

    def test_published_edits_require_archive_reopen_and_fresh_review(self):
        listing = self.publish()
        self.act(self.owner)
        self.assertEqual(self.client.patch(self.url(listing), {"title": "Unreviewed change"}).status_code, 409)
        self.assertEqual(self.client.delete(self.url(listing)).status_code, 204)
        self.assertEqual(self.guest.get(f"/api/v1/properties/{listing.pk}/").status_code, 404)
        reopened = self.client.post(self.url(listing, "reopen/"))
        self.assertEqual(reopened.data["status"], "DRAFT")
        self.assertIsNone(reopened.data["published_at"])
        self.assertEqual(self.client.patch(self.url(listing), {"title": "Corrected title"}).status_code, 200)
        self.assertEqual(self.guest.get("/api/v1/properties/").data["count"], 0)
        self.assertTrue(PropertyReview.objects.filter(listing=listing).exists())

    def test_rejection_requires_reason_then_allows_correction_and_resubmission(self):
        listing = self.complete()
        services.submit_listing(actor=self.owner, listing_id=listing.pk)
        self.act(self.staff)
        path = f"/api/v1/properties/staff/{listing.pk}/review/"
        self.assertEqual(self.client.post(path, {"decision": "REJECTED"}).status_code, 400)
        response = self.client.post(path, {"decision": "REJECTED", "reason": "Improve the description"})
        self.assertEqual(response.data["status"], "REJECTED")
        self.act(self.owner)
        self.assertEqual(self.client.patch(self.url(listing), {"description": "A corrected description"}).status_code, 200)
        self.assertEqual(self.client.post(self.url(listing, "submit/")).data["status"], "PENDING")
        self.assertEqual(listing.reviews.count(), 1)

    def test_review_is_single_use_and_invalid_decisions_do_not_change_status(self):
        listing = self.complete()
        services.submit_listing(actor=self.owner, listing_id=listing.pk)
        self.act(self.staff)
        path = f"/api/v1/properties/staff/{listing.pk}/review/"
        self.assertEqual(self.client.post(path, {"decision": "DRAFT"}).status_code, 400)
        self.assertEqual(self.client.post(path, {"decision": "APPROVED"}).status_code, 200)
        self.assertEqual(self.client.post(path, {"decision": "REJECTED", "reason": "Again"}).status_code, 409)

    def test_staff_flag_and_view_only_permission_cannot_publish(self):
        listing = self.complete()
        services.submit_listing(actor=self.owner, listing_id=listing.pk)
        unscoped = User.objects.create_user("unscoped@example.com", role="ADMIN", email_verified=True)
        self.act(unscoped)
        self.assertEqual(self.client.get("/api/v1/properties/staff/").status_code, 403)
        self.staff_role.permission_records.set(AccountPermission.objects.filter(code="properties.view"))
        self.act(self.staff)
        self.assertEqual(self.client.get("/api/v1/properties/staff/").status_code, 200)
        self.assertEqual(self.client.post(f"/api/v1/properties/staff/{listing.pk}/review/", {"decision": "APPROVED"}).status_code, 403)

    def test_owner_cannot_self_review_after_promotion_to_staff(self):
        listing = self.complete()
        services.submit_listing(actor=self.owner, listing_id=listing.pk)
        self.owner.role = "ADMIN"
        self.owner.save()
        self.owner.custom_roles.add(self.staff_role)
        with self.assertRaises(PermissionDenied):
            services.review_listing(actor=self.owner, listing_id=listing.pk, decision="APPROVED")

    def test_disabled_owner_or_marketplace_role_immediately_hides_public_content(self):
        listing = self.publish()
        self.owner.is_active = False
        self.owner.save()
        self.assertEqual(self.guest.get(f"/api/v1/properties/{listing.pk}/").status_code, 404)
        self.owner.is_active = True
        self.owner.save()
        CustomAccountRole.objects.filter(key="property-owner").update(is_active=False)
        self.assertEqual(self.guest.get("/api/v1/properties/").data["count"], 0)

    def test_owner_ineligibility_between_submission_and_review_prevents_publication(self):
        listing = self.complete()
        services.submit_listing(actor=self.owner, listing_id=listing.pk)
        self.owner.email_verified = False
        self.owner.save()
        self.act(self.staff)
        self.assertEqual(self.client.post(f"/api/v1/properties/staff/{listing.pk}/review/", {"decision": "APPROVED"}).status_code, 403)
        listing.refresh_from_db()
        self.assertEqual(listing.status, "PENDING")

    def test_agent_must_be_authorized_before_creating_for_owner(self):
        self.act(self.agent)
        fields = {**self.fields, "owner_id": str(self.owner.pk)}
        self.assertEqual(self.client.post("/api/v1/properties/my/", fields, format="json").status_code, 403)
        services.authorize_agent(actor=self.owner, agent_id=self.agent.pk)
        response = self.client.post("/api/v1/properties/my/", fields, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["owner_id"], str(self.owner.pk))
        self.assertEqual(response.data["agent_id"], str(self.agent.pk))
        self.assertEqual(response.data["created_by_id"], str(self.agent.pk))

    def test_authorization_does_not_let_agent_manage_unassigned_owner_listings(self):
        services.authorize_agent(actor=self.owner, agent_id=self.agent.pk)
        listing = self.draft()
        self.act(self.agent)
        self.assertEqual(self.client.get(self.url(listing)).status_code, 404)
        services.assign_agent(actor=self.owner, listing_id=listing.pk, agent_id=self.agent.pk)
        self.assertEqual(self.client.get(self.url(listing)).status_code, 200)

    def test_revocation_and_assignment_removal_end_agent_access(self):
        grant = services.authorize_agent(actor=self.owner, agent_id=self.agent.pk)
        listing = self.draft(agent_id=self.agent.pk)
        self.act(self.agent)
        self.assertEqual(self.client.patch(self.url(listing), {"title": "Authorized change"}).status_code, 200)
        services.revoke_authorization(actor=self.owner, authorization_id=grant.pk)
        self.assertEqual(self.client.get(self.url(listing)).status_code, 404)
        services.authorize_agent(actor=self.owner, agent_id=self.agent.pk)
        services.assign_agent(actor=self.owner, listing_id=listing.pk, agent_id=None)
        self.assertEqual(self.client.get(self.url(listing)).status_code, 404)

    def test_only_owner_can_grant_revoke_or_assign_agents(self):
        self.act(self.agent)
        self.assertEqual(self.client.post("/api/v1/properties/authorizations/", {"agent_id": str(self.agent.pk)}).status_code, 403)
        grant = services.authorize_agent(actor=self.owner, agent_id=self.agent.pk)
        listing = self.draft()
        self.assertEqual(self.client.delete(f"/api/v1/properties/authorizations/{grant.pk}/").status_code, 404)
        self.assertEqual(self.client.post(self.url(listing, "agent/"), {"agent_id": str(self.agent.pk)}).status_code, 404)

    def test_regrant_is_idempotent_and_preserves_authorization_identity(self):
        grant = services.authorize_agent(actor=self.owner, agent_id=self.agent.pk)
        services.revoke_authorization(actor=self.owner, authorization_id=grant.pk)
        replacement = services.authorize_agent(actor=self.owner, agent_id=self.agent.pk)
        self.assertEqual(grant.pk, replacement.pk)
        self.assertTrue(replacement.is_active)

    def test_revoked_delegation_blocks_pending_publication_until_owner_removes_agent(self):
        grant = services.authorize_agent(actor=self.owner, agent_id=self.agent.pk)
        listing = self.complete(agent_id=self.agent.pk)
        services.submit_listing(actor=self.agent, listing_id=listing.pk)
        services.revoke_authorization(actor=self.owner, authorization_id=grant.pk)
        with self.assertRaises(PermissionDenied):
            services.review_listing(actor=self.staff, listing_id=listing.pk, decision="APPROVED")
        services.assign_agent(actor=self.owner, listing_id=listing.pk, agent_id=None)
        self.assertEqual(services.review_listing(actor=self.staff, listing_id=listing.pk, decision="APPROVED").status, "PUBLISHED")

    def test_owner_and_agent_assignment_cannot_be_changed_via_content_patch(self):
        listing = self.draft()
        self.act(self.owner)
        self.assertEqual(self.client.patch(self.url(listing), {"owner_id": str(self.other.pk)}).status_code, 400)
        self.assertEqual(self.client.patch(self.url(listing), {"agent_id": str(self.agent.pk)}).status_code, 400)
        listing.refresh_from_db()
        self.assertEqual(listing.owner_id, self.owner.pk)

    def test_photos_are_private_before_publication_sanitized_and_hidden_after_archive(self):
        listing = self.complete()
        photo = listing.photos.get()
        self.assertEqual(self.guest.get(f"/api/v1/properties/media/{photo.pk}/").status_code, 404)
        self.act(self.owner)
        private = self.client.get(self.url(listing, f"photos/{photo.pk}/file/"))
        self.assertEqual(private.status_code, 200)
        payload = b"".join(private.streaming_content)
        private.close()
        self.assertEqual(Image.open(BytesIO(payload)).format, "JPEG")
        services.submit_listing(actor=self.owner, listing_id=listing.pk)
        services.review_listing(actor=self.staff, listing_id=listing.pk, decision="APPROVED")
        public = self.guest.get(f"/api/v1/properties/media/{photo.pk}/")
        self.assertEqual(public.status_code, 200)
        self.assertEqual(public["Cache-Control"], "private, no-store")
        public.close()
        services.archive_listing(actor=self.owner, listing_id=listing.pk)
        self.assertEqual(self.guest.get(f"/api/v1/properties/media/{photo.pk}/").status_code, 404)

    def test_upload_validation_rejects_fake_files_and_limits_photo_count(self):
        listing = self.draft()
        self.act(self.owner)
        fake = SimpleUploadedFile("fake.png", b"not an image", "image/png")
        self.assertEqual(self.client.post(self.url(listing, "photos/"), {"image": fake}, format="multipart").status_code, 400)
        for _ in range(10):
            services.add_photo(actor=self.owner, listing_id=listing.pk, image=self.image())
        with self.assertRaises(ValidationError):
            services.add_photo(actor=self.owner, listing_id=listing.pk, image=self.image())

    def test_photo_delete_requires_editable_owned_listing_and_cleans_storage_after_commit(self):
        listing = self.complete()
        photo = listing.photos.get()
        storage, name = photo.image.storage, photo.image.name
        self.act(self.other)
        self.assertEqual(self.client.delete(self.url(listing, f"photos/{photo.pk}/")).status_code, 404)
        self.act(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(self.url(listing, f"photos/{photo.pk}/"))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(PropertyPhoto.objects.filter(pk=photo.pk).exists())
        self.assertFalse(storage.exists(name))

    def test_public_filters_pagination_and_currency_validation(self):
        cheap = self.publish(price=Decimal("100"), bedrooms=2)
        self.publish(price=Decimal("300"), bedrooms=4, city="Abuja")
        response = self.guest.get("/api/v1/properties/?currency=NGN&max_price=150&ordering=price")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], str(cheap.pk))
        self.assertIn("next", response.data)
        self.assertEqual(self.guest.get("/api/v1/properties/?min_price=100").status_code, 400)
        self.assertEqual(self.guest.get("/api/v1/properties/?currency=NGN&min_price=200&max_price=100").status_code, 400)
        self.assertEqual(self.guest.get("/api/v1/properties/?property_type=FAKE").status_code, 400)
        self.assertEqual(self.guest.get("/api/v1/properties/?city=lagos&min_bedrooms=2").data["count"], 1)

    def test_staff_archive_requires_scope_and_reason_and_removes_public_listing(self):
        listing = self.publish()
        self.act(self.staff)
        path = f"/api/v1/properties/staff/{listing.pk}/archive/"
        self.assertEqual(self.client.post(path, {}).status_code, 400)
        response = self.client.post(path, {"reason": "Incorrect marketing information"})
        self.assertEqual(response.data["status"], "ARCHIVED")
        self.assertEqual(self.guest.get(f"/api/v1/properties/{listing.pk}/").status_code, 404)
        self.assertTrue(listing.reviews.filter(decision="ARCHIVED").exists())

    def test_django_admin_is_read_only_even_for_super_admin(self):
        request = RequestFactory().get("/admin/")
        request.user = self.root
        model_admin = admin.site._registry[PropertyListing]
        self.assertTrue(model_admin.has_view_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))
