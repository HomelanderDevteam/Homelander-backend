"""Verify private upload validation and ownership without touching real media."""
from io import BytesIO

from PIL import Image
from pypdf import PdfWriter
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.accounts.serializers import KYCSubmitSerializer


# Regression checks for KYCTests using isolated test fixtures.
class KYCTests(TestCase):
    # Verify that pdf contents are parsed.
    def test_pdf_contents_are_parsed(self):
        # A real PDF passes; arbitrary bytes with the same suffix do not.
        buffer = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.write(buffer)
        for payload, expected in [(buffer.getvalue(), True), (b"fake pdf", False)]:
            serializer = KYCSubmitSerializer(data={
                "document_types": ["PASSPORT"],
                "documents": [SimpleUploadedFile("id.pdf", payload)],
            })
            self.assertEqual(serializer.is_valid(), expected, serializer.errors)

    # Prepare a fresh client, account, or isolated storage for each test.
    def setUp(self):
        # Keep document fixtures isolated from real uploads and filesystem permissions.
        override = override_settings(STORAGES={
            "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        })
        override.enable()
        self.addCleanup(override.disable)
        self.user = User.objects.create_user("kyc@example.com", "Strong-Password-123", email_verified=True)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    # Send a multipart document fixture through the real KYC endpoint.
    def upload(self, contents):
        return self.client.post("/api/v1/auth/kyc/", {
            "document_types": ["NATIONAL_ID"],
            "documents": [SimpleUploadedFile("id.png", contents, "image/png")],
        }, format="multipart")

    # Verify that disguised file is rejected.
    def test_disguised_file_is_rejected(self):
        self.assertEqual(self.upload(b"This is not an image").status_code, 400)
        self.assertFalse(self.user.kyc_submissions.exists())

    # Verify that valid upload is private and duplicate is rejected.
    def test_valid_upload_is_private_and_duplicate_is_rejected(self):
        buffer = BytesIO()
        Image.new("RGB", (2, 2)).save(buffer, format="PNG")
        response = self.upload(buffer.getvalue())
        self.assertEqual(response.status_code, 201, response.data)
        # Public responses expose document metadata, never private file URLs.
        self.assertNotIn("document", response.data["documents"][0])
        self.assertEqual(self.upload(buffer.getvalue()).status_code, 409)
        other = User.objects.create_user("other@example.com", "Strong-Password-123", email_verified=True)
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get("/api/v1/auth/kyc/").data, {"status": "NOT_SUBMITTED"})
