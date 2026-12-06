# Database records and constraints owned by this feature.
import uuid

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
import os

from common.phone import normalize_phone

from .managers import UserManager

# Use one lowercase, whitespace-free representation for account email.
def _clean_email(value):
    return (value or "").strip().lower()


# Account identity, login fields, and Django permission flags.
class User(AbstractBaseUser, PermissionsMixin):
    """
    HomeLander user account.
    Email is the primary login identifier.
    Phone number is optional.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)

    email = models.EmailField(
        max_length=255,
        unique=True,
    )

    google_sub = models.CharField(
        max_length=255,
        unique=True,
        null=True,
        blank=True,
    )

    # NULL lets multiple accounts omit a phone number despite its uniqueness constraint.
    phone_number = models.CharField(
        max_length=20,
        unique=True,
        null=True,
        blank=True,
    )

    is_active = models.BooleanField(default=True)
    # Verification applies to the current email address, not just the account.
    email_verified = models.BooleanField(default=False)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    # Configure User fields, database options, or serializer exposure.
    class Meta:
        db_table = "users"
        ordering = ["-date_joined"]

    # Provide a readable label for staff screens and Django object displays.
    def __str__(self):
        return f"{self.full_name} ({self.email})"

    # Build the display name without leaving whitespace when a name is absent.
    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    # Normalize account identifiers or enforce review rules during model validation.
    def clean(self):
        super().clean()

        self.email = _clean_email(self.email)

        if self.phone_number:
            try:
                self.phone_number = normalize_phone(self.phone_number)
            except ValueError as exc:
                raise ValidationError({"phone_number": str(exc)})
        else:
            self.phone_number = None


    # Normalize account data before persistence.
    def save(self, *args, **kwargs):
        # Normalize direct ORM writes as well as API and admin submissions.
        self.clean()
        if not self._state.adding:
            previous_email = type(self).objects.filter(pk=self.pk).values_list("email", flat=True).first()
            if previous_email != self.email:
                self.email_verified = False
                if kwargs.get("update_fields") is not None:
                    kwargs["update_fields"] = set(kwargs["update_fields"]) | {"email_verified"}
        if not self.email:
            raise ValidationError({"email": "An email address is required."})
        super().save(*args, **kwargs)

# Generate an unpredictable filename under the submitting user's private directory.
def kyc_upload_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return f"kyc/{instance.kyc_submission.user_id}/{uuid.uuid4().hex}{ext}"


# One review attempt; database constraints allow only one pending or approved attempt per user.
class KYCSubmission(models.Model):
    # Stored review states; these values are also used by database constraints.
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="kyc_submissions")
    submission_reference = models.CharField(max_length=100, unique=True, editable=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    submitted_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="kyc_reviews"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    # Configure KYCSubmission fields, database options, or serializer exposure.
    class Meta:
        db_table = "kyc_submissions"
        ordering = ["-submitted_at"]
        constraints = [
            # One PENDING or APPROVED submission per user at a time.
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(status__in=["PENDING", "APPROVED"]),
                name="one_active_kyc_per_user",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["PENDING", "APPROVED", "REJECTED"]),
                name="kyc_status_valid",
            ),
        ]

    # Normalize account identifiers or enforce review rules during model validation.
    def clean(self):
        super().clean()
        if self.status == self.Status.REJECTED and not (self.rejection_reason or "").strip():
            raise ValidationError({"rejection_reason": "Give a reason when rejecting."})
        if self.pk:
            # Reviewed decisions are terminal when validated through the admin form.
            previous = (
                KYCSubmission.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            )
            if previous and previous != self.status and previous != self.Status.PENDING:
                raise ValidationError(
                    {"status": "A reviewed submission can't be changed. The user must submit again."}
                )

    # Generate the submission reference once before persistence.
    def save(self, *args, **kwargs):
        if not self.submission_reference:
            self.submission_reference = f"KYC-{uuid.uuid4().hex[:10].upper()}"
        super().save(*args, **kwargs)

    # Provide a readable label for staff screens and Django object displays.
    def __str__(self):
        return f"{self.submission_reference} ({self.status})"


# A private file and its declared type, attached to one KYC submission.
class KYCDocument(models.Model):
    # Document categories accepted by the upload API.
    class DocumentType(models.TextChoices):  # confirm this list with your teammate
        NATIONAL_ID = "NATIONAL_ID", "National ID"
        PASSPORT = "PASSPORT", "International passport"
        DRIVERS_LICENSE = "DRIVERS_LICENSE", "Driver's licence"
        VOTERS_CARD = "VOTERS_CARD", "Voter's card"
        SELFIE = "SELFIE", "Selfie"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kyc_submission = models.ForeignKey(KYCSubmission, on_delete=models.CASCADE, related_name="documents")
    document_type = models.CharField(max_length=50, choices=DocumentType.choices)
    document = models.FileField(upload_to=kyc_upload_path)
    uploaded_at = models.DateTimeField(default=timezone.now)

    # Configure KYCDocument fields, database options, or serializer exposure.
    class Meta:
        db_table = "kyc_documents"


