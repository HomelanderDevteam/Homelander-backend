# Validate API input and declare public response fields.
import os
from io import BytesIO

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from common.phone import normalize_phone
from .models import KYCDocument, KYCSubmission, User


# Translate Django password validation messages into REST API errors.
def _validate_new_password(password, user):
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages))


# ---------------------------------------------------------------------------
# What the API returns
# ---------------------------------------------------------------------------
# Expose an explicit read-only profile without passwords or Google identity claims.
class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)

    # Configure UserSerializer fields, database options, or serializer exposure.
    class Meta:
        model = User
        fields = ["id", "first_name", "last_name", "full_name", "phone_number", "email", "email_verified", "is_staff", "date_joined"]
        read_only_fields = fields


# Describe the profile and token response for generated API documentation.
class AuthResponseSerializer(serializers.Serializer):
    """Documentation only: the shape returned by register and login."""

    user = UserSerializer()
    access = serializers.CharField()
    refresh = serializers.CharField()


# Describe access and refresh tokens in password-change responses.
class TokenPairSerializer(serializers.Serializer):
    """Documentation only."""

    access = serializers.CharField()
    refresh = serializers.CharField()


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

        # Supply profile attributes so similarity checks can reject name-based passwords.
        try:
            validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({
                "password": list(exc.messages)
            })

        return attrs



# Accept email and password without exposing password values in responses.
class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(
        help_text="Registered email address"
    )
    password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )

    # Normalize email before lookup or uniqueness checks.
    def validate_email(self, value):
        return value.strip().lower()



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
    refresh = serializers.CharField()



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

        # Keeping the current account's own address is a valid no-op update.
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
