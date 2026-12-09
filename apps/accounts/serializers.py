import os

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


import os

from .models import User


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

    @extend_schema_field(serializers.IntegerField())
    def get_assigned_user_count(self, obj):
        if hasattr(obj, "assigned_user_count"):
            return obj.assigned_user_count
        return obj.users.count()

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


class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    custom_roles = AssignedCustomAccountRoleSerializer(many=True, read_only=True)

    class Meta:
        model = User
        fields = [
            "id", "user_id", "role", "first_name", "last_name", "full_name",
            "phone_number", "email", "email_verified", "is_staff", "is_active", "date_joined",
            "custom_roles",
        ]
        read_only_fields = fields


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

    def validate_email(self, value):
        value = value.strip().lower()

        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )

        return value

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



class LoginSerializer(serializers.Serializer):
    identifier = serializers.CharField(trim_whitespace=True)
    password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )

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

    def validate_phone_number(self, value):
        if not value:
            return None

        try:
            return normalize_phone(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))





class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=False)

    def validate(self, attrs):
        if not attrs.get("refresh"):
            raise serializers.ValidationError({"refresh": "A refresh token is required."})
        return attrs


class RefreshRequestSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=False)



class ProfileUpdateSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(
        max_length=255,
        required=False,
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]

    def validate_email(self, value):
        value = value.strip().lower()

        if User.objects.filter(
            email__iexact=value
        ).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )

        return value



class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    new_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    new_password_confirm = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("The current password is incorrect.")
        return value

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


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetSerializer(EmailTokenSerializer):
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    password_confirm = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({"password_confirm": "Passwords do not match."})
        try:
            validate_password(attrs["password"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs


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


class KYCSubmitSerializer(serializers.Serializer):
    document_types = serializers.ListField(
        child=serializers.ChoiceField(choices=KYCDocument.DocumentType.choices),
        allow_empty=False, max_length=KYC_MAX_DOCUMENTS,
    )
    documents = serializers.ListField(
        child=serializers.FileField(), allow_empty=False, max_length=KYC_MAX_DOCUMENTS,
    )

    def validate_documents(self, files):
        for f in files:
            if os.path.splitext(f.name)[1].lower() not in KYC_ALLOWED_EXTENSIONS:
                raise serializers.ValidationError("Only JPG, PNG or PDF files are allowed.")
            if f.size > KYC_MAX_FILE_SIZE:
                raise serializers.ValidationError("Each file must be 5 MB or smaller.")
        return files

    def validate(self, attrs):
        if len(attrs["document_types"]) != len(attrs["documents"]):
            raise serializers.ValidationError(
                "Send one document type for each file, in the same order."
            )
        return attrs


class KYCSubmissionSerializer(serializers.ModelSerializer):
    documents = serializers.SerializerMethodField()

    class Meta:
        model = KYCSubmission
        fields = ["id", "submission_reference", "status", "submitted_at",
                  "reviewed_at", "rejection_reason", "documents"]
        read_only_fields = fields

    def get_documents(self, obj):
        # No file links on purpose: KYC files are never exposed to the app.
        return [{"id": str(d.id), "document_type": d.document_type, "uploaded_at": d.uploaded_at}
                for d in obj.documents.all()]