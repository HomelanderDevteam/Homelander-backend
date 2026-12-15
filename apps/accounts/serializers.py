from .models import AgentApplication, OwnerApplication
import os
from io import BytesIO
from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from django.utils.text import slugify
from drf_spectacular.utils import extend_schema_field

from .access_control import ACCOUNT_PERMISSION_CODES
from common.phone import normalize_phone
from .models import (
    AccountPermission,
    CustomAccountRole,
    KYCDocument,
    KYCSubmission,
    RoleAssignmentHistory,
    SecurityAuditEvent,
    User,
)


# Translate Django password validation messages into REST API errors.
def _validate_new_password(password, user):
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages))


# ---------------------------------------------------------------------------
# What the API returns
# ---------------------------------------------------------------------------
class CustomAccountRoleSerializer(serializers.ModelSerializer):
    assigned_user_count = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()
    is_system = serializers.BooleanField(read_only=True, default=False)
    created_by_user_id = serializers.CharField(
        source="created_by.user_id",
        read_only=True,
        allow_null=True,
    )
    updated_by_user_id = serializers.CharField(
        source="updated_by.user_id",
        read_only=True,
        allow_null=True,
    )

    # Reuse the annotated count when available to avoid an extra query per role.
    @extend_schema_field(serializers.IntegerField())
    def get_assigned_user_count(self, obj):
        if hasattr(obj, "assigned_user_count"):
            return obj.assigned_user_count
        return obj.users.count()

    # Return only active permission codes from the assigned role records.
    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_permissions(self, obj):
        return sorted(
            permission.code
            for permission in obj.permission_records.all()
            if permission.is_active
        )

    class Meta:
        model = CustomAccountRole
        fields = [
            "id", "key", "name", "description", "category", "permissions", "is_system",
            "is_active", "assigned_user_count", "created_at", "updated_at",
            "created_by_user_id", "updated_by_user_id",
        ]
        read_only_fields = fields


class AssignedCustomAccountRoleSerializer(serializers.ModelSerializer):
    is_system = serializers.BooleanField(read_only=True, default=False)
    permissions = serializers.SerializerMethodField()

    # Return only active permission codes from the assigned role records.
    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_permissions(self, obj):
        return sorted(
            permission.code
            for permission in obj.permission_records.all()
            if permission.is_active
        )

    class Meta:
        model = CustomAccountRole
        fields = [
            "id", "key", "name", "description", "category", "permissions",
            "is_system", "is_active",
        ]
        read_only_fields = fields


class RoleDefinitionSerializer(serializers.Serializer):
    id = serializers.UUIDField(required=False, allow_null=True)
    key = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    category = serializers.CharField()
    permissions = serializers.ListField(child=serializers.CharField())
    is_system = serializers.BooleanField()
    is_active = serializers.BooleanField()
    assigned_user_count = serializers.IntegerField()
    created_at = serializers.DateTimeField(required=False, allow_null=True)
    updated_at = serializers.DateTimeField(required=False, allow_null=True)
    created_by_user_id = serializers.CharField(required=False, allow_null=True)
    updated_by_user_id = serializers.CharField(required=False, allow_null=True)


class PermissionCatalogItemSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()
    group = serializers.CharField()
    assignable = serializers.BooleanField()
    is_active = serializers.BooleanField()


class RoleCatalogResponseSerializer(serializers.Serializer):
    roles = RoleDefinitionSerializer(many=True)
    available_permissions = PermissionCatalogItemSerializer(many=True)


class RoleAssignmentHistorySerializer(serializers.ModelSerializer):
    user_id = serializers.CharField(source="user.user_id", read_only=True)
    actor_user_id = serializers.CharField(source="actor.user_id", read_only=True, allow_null=True)

    class Meta:
        model = RoleAssignmentHistory
        fields = ["id", "user_id", "role_key", "role_name", "action", "actor_user_id", "created_at"]
        read_only_fields = fields


# Expose an explicit read-only profile without passwords or Google identity claims.
class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    custom_roles = AssignedCustomAccountRoleSerializer(many=True, read_only=True)

    # Configure UserSerializer fields, database options, or serializer exposure.
    class Meta:
        model = User
        fields = [
            "id", "user_id", "role", "first_name", "last_name", "full_name",
            "phone_number", "email", "email_verified", "is_staff", "is_active", "date_joined",
            "custom_roles",
        ]
        read_only_fields = fields


# Describe the profile and token response for generated API documentation.
class AuthResponseSerializer(serializers.Serializer):
    """Documentation only: the shape returned by register and login."""

    user = UserSerializer()
    access = serializers.CharField(required=False)
    refresh = serializers.CharField(required=False)


class RegistrationResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()
    user = UserSerializer()


class DetailResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()


class CsrfTokenResponseSerializer(serializers.Serializer):
    csrfToken = serializers.CharField()


class SessionResponseSerializer(serializers.Serializer):
    detail = serializers.CharField(required=False)
    access = serializers.CharField(required=False)
    refresh = serializers.CharField(required=False)


# ---------------------------------------------------------------------------
# What the API accepts. Only the fields listed here can ever be set by the app.
# ---------------------------------------------------------------------------

# Validate identity fields, password confirmation, and password strength before creation.
class RegisterSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100)
    email = serializers.EmailField(max_length=255)
    phone_number = serializers.CharField(
        max_length=20,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )
    password_confirm = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )

    # Normalize email before lookup or uniqueness checks.
    def validate_email(self, value):
        value = value.strip().lower()

        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )

        return value

    # Convert accepted phone formats into the canonical stored representation.
    def validate_phone_number(self, value):
        if not value:
            return None

        try:
            phone = normalize_phone(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))

        if User.objects.filter(phone_number=phone).exists():
            raise serializers.ValidationError(
                "An account with this phone number already exists."
            )

        return phone

    # Require matching passwords and validate strength against the proposed account attributes.
    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({
                "password_confirm": "Passwords do not match."
            })

        candidate = User(
            first_name=attrs["first_name"],
            last_name=attrs["last_name"],
            email=attrs["email"],
            phone_number=attrs.get("phone_number"),
        )

        try:
            validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({
                "password": list(exc.messages)
            })

        return attrs



# Accept email and password without exposing password values in responses.
class LoginSerializer(serializers.Serializer):
    # Retain the email-only request accepted by existing mobile/Postman clients.
    identifier = serializers.CharField(trim_whitespace=True, required=False)
    email = serializers.EmailField(required=False, write_only=True)
    password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )

    # Require a rejection reason and clear stale explanations when approving.
    def validate(self, attrs):
        identifier = attrs.get("identifier")
        email = attrs.pop("email", None)
        if identifier and email and identifier.lower() != email.lower():
            raise serializers.ValidationError("Supply either email or identifier, or matching values.")
        if not identifier and not email:
            raise serializers.ValidationError({"identifier": "Email, phone number or public user ID is required."})
        attrs["identifier"] = identifier or email
        return attrs

# Accept an ID token and normalize an optional phone number.
class GoogleAuthSerializer(serializers.Serializer):
    id_token = serializers.CharField(
        write_only=True,
        trim_whitespace=True,
    )

    phone_number = serializers.CharField(
        max_length=20,
        required=False,
        allow_null=True,
        allow_blank=True,
    )

    # Convert accepted phone formats into the canonical stored representation.
    def validate_phone_number(self, value):
        if not value:
            return None

        try:
            return normalize_phone(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))





# Require the refresh token that the logout service will blacklist.
class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=False)

    # Require a rejection reason and clear stale explanations when approving.
    def validate(self, attrs):
        if not attrs.get("refresh"):
            raise serializers.ValidationError({"refresh": "A refresh token is required."})
        return attrs


class RefreshRequestSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=False)



# Limit editable profile fields and reject another user's email address.
class ProfileUpdateSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(
        max_length=255,
        required=False,
    )

    # Configure ProfileUpdateSerializer fields, database options, or serializer exposure.
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]

    # Normalize email before lookup or uniqueness checks.
    def validate_email(self, value):
        value = value.strip().lower()

        if User.objects.filter(
            email__iexact=value
        ).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )

        return value



# Check the current password, new password strength, and confirmation.
class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    new_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    new_password_confirm = serializers.CharField(write_only=True, style={"input_type": "password"})

    # Require knowledge of the current password before accepting a change.
    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("The current password is incorrect.")
        return value

    # Require matching new passwords and apply the configured strength validators.
    def validate(self, attrs):
        if attrs["new_password"] != attrs["new_password_confirm"]:
            raise serializers.ValidationError({"new_password_confirm": "Passwords do not match."})
        try:
            validate_password(attrs["new_password"], user=self.context["request"].user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": list(exc.messages)})
        return attrs


class EmailTokenSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()






class AdminCreateSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100)
    email = serializers.EmailField(max_length=255)
    phone_number = serializers.CharField(max_length=20, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value

    def validate_phone_number(self, value):
        if not value:
            return None
        try:
            value = normalize_phone(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))
        if User.objects.filter(phone_number=value).exists():
            raise serializers.ValidationError("This phone number is already registered.")
        return value

    def validate_password(self, value):
        _validate_new_password(value, None)
        return value


class AdminUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["is_active", "role"]

    def validate_role(self, value):
        if value not in (User.Role.USER, User.Role.ADMIN):
            raise serializers.ValidationError("Only USER or ADMIN roles can be assigned here.")
        if value == User.Role.USER and self.instance.role == User.Role.SUPER_ADMIN:
            raise serializers.ValidationError("A Super Admin cannot be demoted through this endpoint.")
        return value


class SecurityAuditEventSerializer(serializers.ModelSerializer):
    actor_user_id = serializers.CharField(source="actor.user_id", allow_null=True, read_only=True)

    class Meta:
        model = SecurityAuditEvent
        fields = ["id", "actor_user_id", "action", "target_user_id", "details", "created_at"]
        read_only_fields = fields


class UserActivationSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["is_active"]


class UserRoleUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["role"]

    def validate_role(self, value):
        if value not in (User.Role.ADMIN, User.Role.SUPER_ADMIN):
            raise serializers.ValidationError("A normal user can only be promoted to ADMIN or SUPER_ADMIN.")
        return value


# Validate assignable permission codes and allowed categories before role creation.
class CustomAccountRoleCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    category = serializers.ChoiceField(
        choices=[
            CustomAccountRole.Category.CUSTOM,
            CustomAccountRole.Category.MARKETPLACE,
            CustomAccountRole.Category.OPERATIONAL,
        ],
        required=False,
        default=CustomAccountRole.Category.CUSTOM,
    )
    permissions = serializers.ListField(
        child=serializers.ChoiceField(choices=sorted(ACCOUNT_PERMISSION_CODES)),
        allow_empty=True,
    )

    def validate_name(self, value):
        value = value.strip()
        key = slugify(value)
        if not key:
            raise serializers.ValidationError("Enter a role name containing letters or numbers.")
        if key.upper().replace("-", "_") in User.Role.values:
            raise serializers.ValidationError("This name is reserved for a built-in account role.")
        if CustomAccountRole.objects.filter(key=key).exists():
            raise serializers.ValidationError("A role with this name already exists.")
        return value

    def validate_permissions(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError("Permissions must not contain duplicates.")
        return value


# Reject changes to protected system roles and unsupported permissions.
class CustomAccountRoleUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80, required=False)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    permissions = serializers.ListField(
        child=serializers.ChoiceField(choices=sorted(ACCOUNT_PERMISSION_CODES)),
        allow_empty=True,
        required=False,
    )
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value):
        value = value.strip()
        key = slugify(value)
        if not key:
            raise serializers.ValidationError("Enter a role name containing letters or numbers.")
        if key.upper().replace("-", "_") in User.Role.values:
            raise serializers.ValidationError("This name is reserved for a built-in account role.")
        role = self.instance
        if CustomAccountRole.objects.exclude(pk=role.pk).filter(key=key).exists():
            raise serializers.ValidationError("A role with this name already exists.")
        if CustomAccountRole.objects.exclude(pk=role.pk).filter(name__iexact=value).exists():
            raise serializers.ValidationError("A role with this name already exists.")
        return value

    def validate_permissions(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError("Permissions must not contain duplicates.")
        return value


# Validate target role IDs before applying account-category restrictions.
class CustomAccountRoleAssignmentSerializer(serializers.Serializer):
    role_ids = serializers.ListField(
        child=serializers.UUIDField(),
        allow_empty=True,
    )

    def validate_role_ids(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError("Role IDs must not contain duplicates.")
        roles = CustomAccountRole.objects.filter(id__in=value)
        if roles.count() != len(value):
            raise serializers.ValidationError("One or more selected roles do not exist.")
        return list(roles)


KYC_ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf"}
KYC_MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB
KYC_MAX_DOCUMENTS = 5


# Validate upload types, content, size, count, and document-to-file alignment.
class KYCSubmitSerializer(serializers.Serializer):
    document_types = serializers.ListField(
        child=serializers.ChoiceField(choices=KYCDocument.DocumentType.choices),
        allow_empty=False, max_length=KYC_MAX_DOCUMENTS,
    )
    documents = serializers.ListField(
        child=serializers.FileField(), allow_empty=False, max_length=KYC_MAX_DOCUMENTS,
    )

    # Decode file contents and enforce allowed formats and per-file size limits.
    def validate_documents(self, files):
        for f in files:
            if os.path.splitext(f.name)[1].lower() not in KYC_ALLOWED_EXTENSIONS:
                raise serializers.ValidationError("Only JPG, PNG or PDF files are allowed.")
            if f.size > KYC_MAX_FILE_SIZE:
                raise serializers.ValidationError("Each file must be 5 MB or smaller.")
            # Parse bytes: extensions and MIME types are supplied by the client.
            extension = os.path.splitext(f.name)[1].lower()
            try:
                payload = f.read()
                if extension == ".pdf":
                    pdf = PdfReader(BytesIO(payload), strict=True)
                    if pdf.is_encrypted or not pdf.pages:
                        raise ValueError("PDF must be readable and contain pages.")
                else:
                    with Image.open(BytesIO(payload)) as image:
                        expected = "PNG" if extension == ".png" else "JPEG"
                        if image.format != expected:
                            raise ValueError("Image format does not match its extension.")
                        image.verify()
            except (ValueError, OSError, UnidentifiedImageError, PdfReadError,
                    Image.DecompressionBombError) as exc:
                raise serializers.ValidationError("Upload a valid, readable JPG, PNG or PDF file.") from exc
            finally:
                # Rewind so private storage receives the entire validated file.
                f.seek(0)
        return files

    # Require one declared document type for every uploaded file.
    def validate(self, attrs):
        if len(attrs["document_types"]) != len(attrs["documents"]):
            raise serializers.ValidationError(
                "Send one document type for each file, in the same order."
            )
        return attrs


# Return review status and document metadata without private file paths.
class KYCSubmissionSerializer(serializers.ModelSerializer):
    documents = serializers.SerializerMethodField()

    # Configure KYCSubmissionSerializer fields, database options, or serializer exposure.
    class Meta:
        model = KYCSubmission
        fields = ["id", "submission_reference", "status", "submitted_at",
                  "reviewed_at", "rejection_reason", "documents"]
        read_only_fields = fields

    # Serialize safe document metadata without exposing the stored file location.
    def get_documents(self, obj) -> list[dict]:
        # No file links on purpose: KYC files are never exposed to the app.
        return [{"id": str(d.id), "document_type": d.document_type, "uploaded_at": d.uploaded_at}
                for d in obj.documents.all()]


class KYCNotSubmittedSerializer(serializers.Serializer):
    """Document the smaller response returned before an account has submitted any KYC."""
    status = serializers.ChoiceField(choices=["NOT_SUBMITTED"], read_only=True)


# Accept only terminal decisions, requiring an explanation for rejection.
class KYCReviewSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[
            KYCSubmission.Status.APPROVED,
            KYCSubmission.Status.REJECTED,
        ]
    )

    rejection_reason = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )

    # Require a rejection reason and clear stale explanations when approving.
    def validate(self, attrs):
        decision = attrs["decision"]
        rejection_reason = attrs.get("rejection_reason", "").strip()

        if decision == KYCSubmission.Status.REJECTED:
            if not rejection_reason:
                raise serializers.ValidationError({
                    "rejection_reason": "A reason is required when rejecting KYC."
                })

        if decision == KYCSubmission.Status.APPROVED:
            attrs["rejection_reason"] = ""

        return attrs


# Only applicant-supplied experience, explanation, and location fields are writable.
class AgentApplicationSubmitSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentApplication
        fields = [
            "experience",
            "application_details",
            "country",
            "state",
            "postal_code",
        ]


# Allow an application explanation without accepting review or role fields.
class OwnerApplicationSubmitSerializer(serializers.ModelSerializer):
    class Meta:
        model = OwnerApplication
        fields = [
            "application_details",
        ]


# Expose immutable application status and evidence, including applicant identity for reviewers.
class AgentApplicationSerializer(serializers.ModelSerializer):
    # Staff need to identify the applicant; UUID remains distinct from the public account ID.
    applicant_id = serializers.UUIDField(source="user_id", read_only=True)
    applicant_email = serializers.EmailField(source="user.email", read_only=True)
    class Meta:
        model = AgentApplication
        fields = [
            "id",
            "applicant_id", "applicant_email",
            "experience",
            "application_details",
            "status",
            "submitted_at",
            "country",
            "state",
            "postal_code",
            "reviewed_at",
            "rejection_reason",
        ]
        read_only_fields = fields


# Expose immutable owner application evidence and the recorded decision.
class OwnerApplicationSerializer(serializers.ModelSerializer):
    applicant_id = serializers.UUIDField(source="user_id", read_only=True)
    applicant_email = serializers.EmailField(source="user.email", read_only=True)
    class Meta:
        model = OwnerApplication
        fields = [
            "id",
            "applicant_id", "applicant_email",
            "application_details",
            "status",
            "submitted_at",
            "reviewed_at",
            "rejection_reason",
        ]
        read_only_fields = fields


class KYCAdminSubmissionSerializer(KYCSubmissionSerializer):
    """Staff receive applicant identity without exposing document file URLs."""
    applicant_id = serializers.UUIDField(source="user_id", read_only=True)
    applicant_email = serializers.EmailField(source="user.email", read_only=True)

    def get_documents(self, obj) -> list[dict]:
        # This API route still checks reviewer permission; it is not a public media URL.
        documents = super().get_documents(obj)
        for document in documents:
            document["download_path"] = f"/api/v1/auth/kyc/admin/documents/{document['id']}/"
        return documents

    class Meta(KYCSubmissionSerializer.Meta):
        fields = [*KYCSubmissionSerializer.Meta.fields, "applicant_id", "applicant_email"]
        read_only_fields = fields
