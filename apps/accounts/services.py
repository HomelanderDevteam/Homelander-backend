"""Business actions for the accounts app (the 'service functions').

Views and serializers stay thin. Every rule lives here, so the API, the staff admin
and background jobs all follow the same rules.
"""



import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.models import update_last_login
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import send_mail
from django.contrib.auth.tokens import default_token_generator
from django.db import IntegrityError, transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from rest_framework.exceptions import (
    AuthenticationFailed,
    PermissionDenied,
    ValidationError,
)

from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)
from rest_framework_simplejwt.tokens import RefreshToken

from common.phone import normalize_phone

from .exceptions import (
    AccountDisabled,
    DuplicateAccount,
    InvalidCredentials,
    KYCAlreadyActive,
)
from .models import KYCDocument, KYCSubmission, User

logger = logging.getLogger(__name__)





def issue_tokens_for_user(user):
    refresh = RefreshToken.for_user(user)
    refresh["role"] = user.role
    refresh["homelander_user_id"] = user.user_id
    refresh["auth_version"] = user.auth_version
    return {"access": str(refresh.access_token), "refresh": str(refresh)}



def register_user(*, first_name, last_name, email, password, phone_number=None):
    """Create an account. Email is required; phone number is optional."""

    try:
        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                phone_number=phone_number,
                email_verified=False,
            )

    except IntegrityError:
        raise DuplicateAccount()

    logger.info("User registered: %s", user.id)
    log_security_event(None, "account_registered", user, {"role": user.role})
    return user

def login_user(*, identifier, password, expected_role=User.Role.USER):
    """Authenticate an account using email, phone number, or its public user ID."""
    identifier = identifier.strip()
    user = User.objects.filter(user_id__iexact=identifier).first()
    if user is None and "@" in identifier:
        user = User.objects.filter(email__iexact=identifier.lower()).first()
    if user is None:
        try:
            phone_number = normalize_phone(identifier)
        except ValueError:
            phone_number = None
        if phone_number:
            user = User.objects.filter(phone_number=phone_number).first()

    if user is None:
        User().set_password(password)
        logger.warning("Login failed: unknown identifier")
        raise InvalidCredentials()

    if not user.check_password(password):
        logger.warning("Login failed: wrong password for user %s", user.id)
        raise InvalidCredentials()

    if not user.is_active:
        logger.warning("Login blocked: inactive user %s", user.id)
        raise AccountDisabled()

    if not user.email_verified:
        raise PermissionDenied("Verify your email address before signing in.")
    if expected_role is not None and user.role != expected_role:
        raise InvalidCredentials()

    update_last_login(None, user)
    log_security_event(user, f"{user.role.lower()}_login", user)
    logger.info("User logged in: %s", user.user_id)

    return user, issue_tokens_for_user(user)


def logout_user(*, refresh_token):
    """Invalidate the refresh token and all access tokens for this account."""
    try:
        token = RefreshToken(refresh_token)
        token.blacklist()
        user_id = token.get("user_id")
        user = User.objects.filter(pk=user_id).first()
        if user is not None:
            revoke_all_tokens(user)
    except TokenError:
        pass


def revoke_all_tokens(user):
    """Log the user out of every device."""
    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)
    user.auth_version += 1
    user.save(update_fields=["auth_version", "updated_at"])


def change_password(*, user, new_password):
    """Change the password, sign out all devices, return fresh tokens for this one.

    The serializer has already checked the old password and the new password's strength.
    """
    with transaction.atomic():
        user.set_password(new_password)
        user.save(update_fields=["password", "updated_at"])
        revoke_all_tokens(user)
    logger.info("Password changed: %s", user.id)
    return issue_tokens_for_user(user)


def update_profile(*, user, **fields):
    old_email = user.email
    for name, value in fields.items():
        setattr(user, name, value)
    email_changed = old_email != user.email
    if email_changed:
        user.email_verified = False
    user.save()
    if email_changed:
        revoke_all_tokens(user)
        send_verification_email(user)
        log_security_event(None, "account_email_changed", user)
    return user


def _account_link(path, user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    query = urlencode({"uid": uid, "token": token})
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}/{path}?{query}"


def send_verification_email(user):
    link = _account_link("verify-email", user)
    send_mail(
        "Verify your HomeLander account",
        f"Hello {user.first_name},\n\nVerify your email address using this link:\n{link}\n",
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
    )


def request_password_reset(*, email):
    user = User.objects.filter(email__iexact=email.strip().lower(), is_active=True).first()
    if user is not None:
        link = _account_link("reset-password", user)
        send_mail(
            "Reset your HomeLander password",
            f"Hello {user.first_name},\n\nReset your password using this link:\n{link}\n",
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=False,
        )
    return None


def get_user_for_email_token(*, uid, token):
    try:
        user_id = force_str(urlsafe_base64_decode(uid))
        user = User.objects.get(pk=user_id)
    except (ValueError, TypeError, OverflowError, User.DoesNotExist):
        return None
    if not default_token_generator.check_token(user, token):
        return None
    return user


def verify_user_email(*, uid, token):
    user = get_user_for_email_token(uid=uid, token=token)
    if user is None or not user.is_active:
        raise InvalidCredentials()
    user.email_verified = True
    user.save(update_fields=["email_verified", "updated_at"])
    log_security_event(None, "email_verified", user)
    return user


def reset_user_password(*, uid, token, password):
    user = get_user_for_email_token(uid=uid, token=token)
    if user is None or not user.is_active:
        raise InvalidCredentials()
    with transaction.atomic():
        user.set_password(password)
        user.save(update_fields=["password", "updated_at"])
        revoke_all_tokens(user)
    log_security_event(None, "password_reset", user)


def log_security_event(actor, action, target=None, details=None):
    from .models import SecurityAuditEvent

    return SecurityAuditEvent.objects.create(
        actor=actor,
        action=action,
        target_user_id=target.user_id if target else "",
        details=details or {},
    )


def create_administrative_user(*, actor, role, **fields):
    if role not in (User.Role.ADMIN, User.Role.SUPER_ADMIN):
        raise ValueError("Administrative account role must be ADMIN or SUPER_ADMIN.")
    create = User.objects.create_superuser if role == User.Role.SUPER_ADMIN else User.objects.create_user
    user = create(
        email=fields["email"],
        password=fields["password"],
        first_name=fields["first_name"],
        last_name=fields["last_name"],
        phone_number=fields.get("phone_number"),
        role=role,
        email_verified=True,
    )
    log_security_event(actor, "administrative_account_created", user, {"role": role})
    return user


def update_administrative_user(*, actor, user, fields):
    if actor.pk == user.pk and fields.get("is_active") is False:
        raise PermissionDenied("You cannot deactivate your own account.")
    old_role = user.role
    for name, value in fields.items():
        setattr(user, name, value)
    user.save()
    if old_role != user.role:
        revoke_all_tokens(user)
        log_security_event(actor, "account_role_changed", user, {"from": old_role, "to": user.role})
    if "is_active" in fields:
        if not user.is_active:
            revoke_all_tokens(user)
        log_security_event(actor, "account_activation_changed", user, {"is_active": user.is_active})
    return user


def promote_user_role(*, actor, user, role):
    if actor.role != User.Role.SUPER_ADMIN:
        raise PermissionDenied("Only a Super Admin can promote a user account.")
    if role not in (User.Role.ADMIN, User.Role.SUPER_ADMIN):
        raise ValidationError("A normal user can only be promoted to ADMIN or SUPER_ADMIN.")

    with transaction.atomic():
        try:
            user = User.objects.select_for_update().get(pk=user.pk, role=User.Role.USER)
        except User.DoesNotExist:
            raise ValidationError("Only normal user accounts can be promoted.")

        old_role = user.role
        user.role = role
        user.save(update_fields=["role", "updated_at"])
        revoke_all_tokens(user)
        log_security_event(actor, "account_role_changed", user, {"from": old_role, "to": role})
    return user


def deactivate_administrative_user(*, actor, user):
    if actor.pk == user.pk:
        raise PermissionDenied("You cannot deactivate your own account.")
    user.is_active = False
    user.save(update_fields=["is_active", "updated_at"])
    revoke_all_tokens(user)
    log_security_event(actor, "administrative_account_deactivated", user)

def submit_kyc(*, user, documents):
    """documents is a list of (document_type, file) pairs."""
    active = KYCSubmission.objects.filter(
        user=user, status__in=[KYCSubmission.Status.PENDING, KYCSubmission.Status.APPROVED]
    )
    if active.exists():
        raise KYCAlreadyActive()
    try:
        with transaction.atomic():
            submission = KYCSubmission.objects.create(user=user)
            for document_type, file in documents:
                KYCDocument.objects.create(
                    kyc_submission=submission, document_type=document_type, document=file
                )
    except IntegrityError:
        # Two requests at the same moment; the database rule caught it.
        raise KYCAlreadyActive()
    logger.info("KYC submitted: %s by user %s", submission.submission_reference, user.id)
    return submission


def verify_google_id_token(token):
    """
    Verify the Google ID token and return its claims.
    Google checks the signature, expiry, issuer and audience.
    """
    if not settings.GOOGLE_CLIENT_ID:
        raise ImproperlyConfigured(
            "GOOGLE_CLIENT_ID has not been configured."
        )

    try:
        claims = id_token.verify_oauth2_token(
            token,
            google_requests.Request(),
            settings.GOOGLE_CLIENT_ID,
        )
    except (ValueError, GoogleAuthError):
        raise AuthenticationFailed("Invalid or expired Google ID token.")

    if not claims.get("sub"):
        raise AuthenticationFailed("Google account ID is missing.")

    if not claims.get("email") or claims.get("email_verified") is not True:
        raise AuthenticationFailed(
            "A verified Google email address is required."
        )

    return claims



def google_authenticate(*, token, phone_number=None):
    """
    Authenticate an existing Google user or register a new one.

    Email is obtained from Google's verified profile.
    Phone number is optional.

    Returns:
        (user, tokens)
    """

    claims = verify_google_id_token(token)

    google_sub = claims["sub"]
    email = claims["email"].strip().lower()

    # Check whether this Google account has already been registered.
    user = User.objects.filter(google_sub=google_sub).first()

    if user:
        if user.role != User.Role.USER:
            raise InvalidCredentials()
        if not user.is_active:
            raise PermissionDenied("This account has been disabled.")

        update_last_login(None, user)
        logger.info("User logged in with Google: %s", user.id)

        return user, issue_tokens_for_user(user)

    # Never automatically link a different account just because
    # it has the same email address.
    if User.objects.filter(email__iexact=email).exists():
        raise ValidationError({
            "email": (
                "An account with this email already exists. "
                "Please log in using your existing method first."
            )
        })

    # Check phone uniqueness only when a phone number is supplied.
    if phone_number and User.objects.filter(
        phone_number=phone_number
    ).exists():
        raise ValidationError({
            "phone_number": "This phone number is already registered."
        })

    # Obtain names from Google's verified profile.
    first_name = claims.get("given_name", "").strip()
    last_name = claims.get("family_name", "").strip()

    if not first_name:
        full_name = claims.get("name", "").strip()
        name_parts = full_name.split(maxsplit=1)

        first_name = name_parts[0] if name_parts else email.split("@")[0]
        last_name = name_parts[1] if len(name_parts) > 1 else ""

    try:
        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=None,
                first_name=first_name,
                last_name=last_name,
                phone_number=phone_number,
                google_sub=google_sub,
            )

    except IntegrityError:
        # Handle simultaneous registration attempts safely.
        user = User.objects.filter(google_sub=google_sub).first()

        if user is None:
            if User.objects.filter(email__iexact=email).exists():
                raise ValidationError({
                    "email": "An account with this email already exists."
                })

            if phone_number and User.objects.filter(
                phone_number=phone_number
            ).exists():
                raise ValidationError({
                    "phone_number": "This phone number is already registered."
                })

            raise ValidationError(
                "Unable to create your account. Please try again."
            )

    if not user.is_active:
        raise PermissionDenied("This account has been disabled.")

    update_last_login(None, user)
    logger.info("New user registered with Google: %s", user.user_id)
    log_security_event(None, "account_registered", user, {"provider": "google"})

    return user, issue_tokens_for_user(user)

