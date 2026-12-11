import uuid
import os

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from common.phone import normalize_phone

from .managers import UserManager


# Use one lowercase, whitespace-free representation for account email.
def _clean_email(value):
    return (value or "").strip().lower()


# Allocate public IDs independently for each account level under a database lock.
class RoleIdSequence(models.Model):
    role = models.CharField(max_length=20, unique=True)
    next_value = models.PositiveBigIntegerField(default=1)


# Store permission codes; inactive entries do not grant access.
class AccountPermission(models.Model):
    code = models.CharField(max_length=80, unique=True)
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    group = models.CharField(max_length=80)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["group", "name"]

    # Display the applicant and decision in staff-facing record labels.
    def __str__(self):
        return self.code


# Group supported permissions with marketplace, operational, or custom assignment rules.
class CustomAccountRole(models.Model):
    class Category(models.TextChoices):
        MARKETPLACE = "MARKETPLACE", "Marketplace"
        OPERATIONAL = "OPERATIONAL", "Operational"
        CUSTOM = "CUSTOM", "Custom"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    key = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=80, unique=True)
    description = models.CharField(max_length=255, blank=True)
    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        default=Category.CUSTOM,
    )
    permission_records = models.ManyToManyField(
        AccountPermission,
        blank=True,
        related_name="roles",
    )
    is_system = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_account_roles",
    )
    updated_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_account_roles",
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    # Display the applicant and decision in staff-facing record labels.
    def __str__(self):
        return self.name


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

    class Role(models.TextChoices):
        USER = "USER", "User"
        ADMIN = "ADMIN", "Admin"
        SUPER_ADMIN = "SUPER_ADMIN", "Super Admin"

    user_id = models.CharField(max_length=32, unique=True, editable=False)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.USER)
    custom_roles = models.ManyToManyField(
        CustomAccountRole,
        blank=True,
        related_name="users",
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

    phone_number = models.CharField(
        max_length=20,
        unique=True,
        null=True,
        blank=True,
    )

    is_active = models.BooleanField(default=True)
    email_verified = models.BooleanField(default=False)
    auth_version = models.PositiveIntegerField(default=0)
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
        return f"{self.full_name} ({self.user_id})"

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
        self.email = _clean_email(self.email)
        if not self.email:
            raise ValidationError({"email": "An email address is required."})
        if self.phone_number:
            try:
                self.phone_number = normalize_phone(self.phone_number)
            except ValueError as exc:
                raise ValidationError({"phone_number": str(exc)})
        else:
            self.phone_number = None

        # Verification belongs to the stored address and cannot survive an email change.
        if not self._state.adding:
            previous_email = type(self).objects.filter(pk=self.pk).values_list("email", flat=True).first()
            if previous_email != self.email:
                self.email_verified = False
                if kwargs.get("update_fields") is not None:
                    kwargs["update_fields"] = set(kwargs["update_fields"]) | {"email_verified"}

        if self.role == self.Role.SUPER_ADMIN:
            self.is_staff = True
            self.is_superuser = True
        elif self.role == self.Role.ADMIN:
            self.is_staff = True
            self.is_superuser = False
        else:
            self.is_staff = False
            self.is_superuser = False

        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"is_staff", "is_superuser"}

        if not self.user_id:
            from django.db import transaction

            with transaction.atomic():
                sequence = RoleIdSequence.objects.select_for_update().get(role=self.role)
                self.user_id = f"HML-{self.role_prefix}-{sequence.next_value:06d}"
                sequence.next_value += 1
                sequence.save(update_fields=["next_value"])
                super().save(*args, **kwargs)
            return

        super().save(*args, **kwargs)

    @property
    def role_prefix(self):
        return {
            self.Role.USER: "USR",
            self.Role.ADMIN: "ADM",
            self.Role.SUPER_ADMIN: "SAD",
        }[self.role]

    # Evaluate active role and permission records rather than trusting JWT role claims.
    def has_access_permission(self, permission):
        return self.custom_roles.filter(
            is_active=True,
            permission_records__code=permission,
            permission_records__is_active=True,
        ).exists()


# Preserve assignment and revocation history even if a role is later deleted.
class RoleAssignmentHistory(models.Model):
    class Action(models.TextChoices):
        ASSIGNED = "ASSIGNED", "Assigned"
        REVOKED = "REVOKED", "Revoked"

    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="role_assignment_history",
    )
    role = models.ForeignKey(
        CustomAccountRole,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assignment_history",
    )
    role_key = models.SlugField(max_length=60)
    role_name = models.CharField(max_length=80)
    action = models.CharField(max_length=10, choices=Action.choices)
    actor = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="role_assignment_actions",
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "created_at"]),
            models.Index(fields=["role", "created_at"]),
        ]

# Record the actor and target of security-sensitive account operations.
class SecurityAuditEvent(models.Model):
    actor = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="security_events",
    )
    action = models.CharField(max_length=64)
    target_user_id = models.CharField(max_length=32, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]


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


# An agent request and its one-time review; it does not change the account level.
class AgentApplication(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="agent_applications",
    )
    experience = models.TextField(null=True, blank=True)
    application_details = models.TextField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    submitted_at = models.DateTimeField(default=timezone.now)
    country = models.CharField(max_length=30)
    state = models.CharField(max_length=30)
    postal_code = models.CharField(max_length=30)
    reviewed_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="agent_application_reviews",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "agent_applications"
        ordering = ["-submitted_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(status__in=["PENDING", "APPROVED"]),
                name="one_active_agent_application_per_user",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["PENDING", "APPROVED", "REJECTED"]
                ),
                name="agent_application_status_valid",
            ),
        ]

    # Validate rejection explanations and prevent changing a completed review through model forms.
    def clean(self):
        # Model forms show friendly errors; services enforce the same rules under row locks.
        super().clean()
        if self.status == "REJECTED" and not (self.rejection_reason or "").strip():
            raise ValidationError({"rejection_reason": "Give a reason when rejecting."})
        previous = type(self).objects.filter(pk=self.pk).values_list("status", flat=True).first()
        if previous and previous != "PENDING" and previous != self.status:
            raise ValidationError({"status": "A reviewed application cannot be changed."})

    # Display the applicant and decision in staff-facing record labels.
    def __str__(self):
        return f"Agent application - {self.user.email} ({self.status})"


# An owner request; approval awards a marketplace role rather than staff privileges.
class OwnerApplication(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="owner_applications",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    application_details = models.TextField(
        null=True,
        blank=True,
    )
    submitted_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="owner_application_reviews",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "owner_applications"
        ordering = ["-submitted_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(status__in=["PENDING", "APPROVED"]),
                name="one_active_owner_application_per_user",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["PENDING", "APPROVED", "REJECTED"]
                ),
                name="owner_application_status_valid",
            ),
        ]

    # Validate rejection explanations and prevent changing a completed review through model forms.
    def clean(self):
        # Model forms show friendly errors; services enforce the same rules under row locks.
        super().clean()
        if self.status == "REJECTED" and not (self.rejection_reason or "").strip():
            raise ValidationError({"rejection_reason": "Give a reason when rejecting."})
        previous = type(self).objects.filter(pk=self.pk).values_list("status", flat=True).first()
        if previous and previous != "PENDING" and previous != self.status:
            raise ValidationError({"status": "A reviewed application cannot be changed."})

    # Display the applicant and decision in staff-facing record labels.
    def __str__(self):
        return f"Owner application - {self.user.email} ({self.status})"
