import uuid
import os

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from common.phone import normalize_phone

from .managers import UserManager


def _clean_email(value):
    return (value or "").strip().lower()


class RoleIdSequence(models.Model):
    role = models.CharField(max_length=20, unique=True)
    next_value = models.PositiveBigIntegerField(default=1)


class AccountPermission(models.Model):
    code = models.CharField(max_length=80, unique=True)
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    group = models.CharField(max_length=80)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["group", "name"]

    def __str__(self):
        return self.code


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

    def __str__(self):
        return self.name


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
    email_verified = models.BooleanField(default=True)
    auth_version = models.PositiveIntegerField(default=0)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    class Meta:
        db_table = "users"
        ordering = ["-date_joined"]

    def __str__(self):
        return f"{self.full_name} ({self.user_id})"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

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

    def has_access_permission(self, permission):
        return self.custom_roles.filter(
            is_active=True,
            permission_records__code=permission,
            permission_records__is_active=True,
        ).exists()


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


def kyc_upload_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return f"kyc/{instance.kyc_submission.user_id}/{uuid.uuid4().hex}{ext}"


class KYCSubmission(models.Model):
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

    def save(self, *args, **kwargs):
        if not self.submission_reference:
            self.submission_reference = f"KYC-{uuid.uuid4().hex[:10].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.submission_reference} ({self.status})"


class KYCDocument(models.Model):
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

    class Meta:
        db_table = "kyc_documents"


