"""Business actions for the accounts app (the 'service functions').

Views and serializers stay thin. Every rule lives here, so the API, the staff admin
and background jobs all follow the same rules.
"""



import logging

from django.conf import settings
from django.contrib.auth.models import update_last_login
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction
from django.utils.text import slugify

from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from rest_framework.exceptions import (
    AuthenticationFailed,
    APIException,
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
from .access_control import ACCOUNT_PERMISSION_CODES
from .models import (
    AccountPermission,
    CustomAccountRole,
    KYCDocument,
    KYCSubmission,
    RoleAssignmentHistory,
    User,
)

logger = logging.getLogger(__name__)

# Public service interface for PR 1 callers; the implementation is isolated from authentication.
from .application_services import (
    submit_agent_application, submit_owner_application, review_agent_application,
    review_owner_application, review_kyc,
)


class AccountRoleInUse(APIException):
    status_code = 409
    default_detail = "This role is assigned to one or more accounts."
    default_code = "account_role_in_use"





# Issue tokens after the caller has checked account eligibility.
def issue_tokens_for_user(user):
    refresh = RefreshToken.for_user(user)
    refresh["role"] = user.role
    refresh["homelander_user_id"] = user.user_id
    refresh["auth_version"] = user.auth_version
    return {"access": str(refresh.access_token), "refresh": str(refresh)}



# Create the account atomically and translate database uniqueness conflicts.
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

# Verify credentials before disclosing deactivation or issuing tokens.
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


# Make logout repeatable by treating unusable refresh tokens as already logged out.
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


# Blacklist outstanding refresh tokens; access-token revocation also depends on password claims.
def revoke_all_tokens(user):
    """Log the user out of every device."""
    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)
    from django.db.models import F
    User.objects.filter(pk=user.pk).update(auth_version=F("auth_version") + 1)
    user.refresh_from_db(fields=["auth_version"])


# Commit the password and refresh-token revocation before issuing replacement tokens.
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


# Persist serializer-approved fields and translate concurrent uniqueness conflicts.
def update_profile(*, user, **fields):
    """Save allowed fields; changing email revokes proof and all existing sessions."""
    old_email = user.email
    for name, value in fields.items():
        setattr(user, name, value)
    try:
        with transaction.atomic():
            user.save()
            if old_email != user.email:
                revoke_all_tokens(user)
                log_security_event(None, "account_email_changed", user)
    except IntegrityError:
        raise DuplicateAccount()
    if old_email != user.email:
        send_verification_email(user)
    return user


# Compatibility adapters use the same purpose-specific email tokens as the original API.
def send_verification_email(user):
    from .email_services import send_verification_email as send
    return send(user)


def request_password_reset(*, email):
    from .email_services import request_password_reset as request_reset
    return request_reset(email)


def verify_user_email(*, uid, token):
    from .email_services import verify_email
    user = verify_email(uid=uid, token=token)
    return user


def reset_user_password(*, uid, token, password):
    from .email_services import reset_password
    reset_password(uid=uid, token=token, new_password=password, new_password_confirm=password)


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


# Promote only normal users and remove assignments incompatible with the new account level.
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
        if role == User.Role.SUPER_ADMIN:
            incompatible_roles = list(user.custom_roles.all())
        else:
            incompatible_roles = list(
                user.custom_roles.filter(category=CustomAccountRole.Category.MARKETPLACE)
            )
        if incompatible_roles:
            user.custom_roles.remove(*incompatible_roles)
            for assigned_role in incompatible_roles:
                RoleAssignmentHistory.objects.create(
                    user=user,
                    role=assigned_role,
                    role_key=assigned_role.key,
                    role_name=assigned_role.name,
                    action=RoleAssignmentHistory.Action.REVOKED,
                    actor=actor,
                )
        revoke_all_tokens(user)
        log_security_event(actor, "account_role_changed", user, {"from": old_role, "to": role})
    return user


# Create only supported role permissions and log the result in the same transaction.
def create_custom_account_role(
    *,
    actor,
    name,
    description="",
    permissions=(),
    category=CustomAccountRole.Category.CUSTOM,
):
    if actor.role != User.Role.SUPER_ADMIN:
        raise PermissionDenied("Only a Super Admin can create account roles.")
    if category == CustomAccountRole.Category.MARKETPLACE and set(permissions) & ACCOUNT_PERMISSION_CODES:
        raise ValidationError("Marketplace roles cannot grant internal account-management permissions.")

    key = slugify(name)
    try:
        with transaction.atomic():
            role = CustomAccountRole.objects.create(
                key=key,
                name=name,
                description=description,
                category=category,
                created_by=actor,
                updated_by=actor,
            )
            permission_records = list(
                AccountPermission.objects.filter(code__in=permissions, is_active=True)
            )
            if len(permission_records) != len(set(permissions)):
                raise ValidationError("One or more selected permissions are unavailable.")
            role.permission_records.set(permission_records)
            log_security_event(actor, "account_role_created", details={"role": role.key})
    except IntegrityError as exc:
        raise ValidationError({"name": "A role with this name already exists."}) from exc

    return role


# Lock the role, validate changes, and revoke sessions for affected accounts.
def update_custom_account_role(*, actor, role, fields):
    if actor.role != User.Role.SUPER_ADMIN:
        raise PermissionDenied("Only a Super Admin can update account roles.")
    if role.is_system:
        raise PermissionDenied("System roles cannot be modified.")

    try:
        with transaction.atomic():
            role = CustomAccountRole.objects.select_for_update().get(pk=role.pk)
            permission_codes = fields.pop("permissions", None)
            if (
                role.category == CustomAccountRole.Category.MARKETPLACE
                and permission_codes is not None
                and set(permission_codes) & ACCOUNT_PERMISSION_CODES
            ):
                raise ValidationError(
                    "Marketplace roles cannot grant internal account-management permissions."
                )
            previous = {
                "name": role.name,
                "description": role.description,
                "permissions": sorted(role.permission_records.values_list("code", flat=True)),
                "is_active": role.is_active,
            }
            for field, value in fields.items():
                setattr(role, field, value)
            if "name" in fields:
                role.key = slugify(role.name)
            role.updated_by = actor
            role.save()
            if permission_codes is not None:
                permissions = list(
                    AccountPermission.objects.filter(code__in=permission_codes, is_active=True)
                )
                if len(permissions) != len(set(permission_codes)):
                    raise ValidationError("One or more selected permissions are unavailable.")
                role.permission_records.set(permissions)

            updated_fields = {
                "name": role.name,
                "description": role.description,
                "permissions": sorted(role.permission_records.values_list("code", flat=True)),
                "is_active": role.is_active,
            }
            if previous != updated_fields:
                for user in role.users.select_for_update():
                    revoke_all_tokens(user)
                log_security_event(
                    actor,
                    "account_role_updated",
                    details={"role": role.key, "from": previous, "to": updated_fields},
                )
    except IntegrityError as exc:
        raise ValidationError({"name": "A role with this name already exists."}) from exc
    return role


# Protect system roles and reject deleting roles that remain assigned.
def delete_custom_account_role(*, actor, role):
    if actor.role != User.Role.SUPER_ADMIN:
        raise PermissionDenied("Only a Super Admin can delete account roles.")

    with transaction.atomic():
        role = CustomAccountRole.objects.select_for_update().get(pk=role.pk)
        if role.is_system:
            raise PermissionDenied("System roles cannot be deleted.")
        if role.users.exists():
            raise AccountRoleInUse()
        key = role.key
        role.delete()
        log_security_event(actor, "account_role_deleted", details={"role": key})


# Lock target records, enforce categories, and record assignment differences.
def assign_custom_account_roles(*, actor, user, roles):
    if actor.role != User.Role.SUPER_ADMIN:
        raise PermissionDenied("Only a Super Admin can assign account roles.")
    if user.role == User.Role.SUPER_ADMIN:
        raise PermissionDenied("Custom roles cannot be assigned to Super Admin accounts.")

    with transaction.atomic():
        try:
            user = User.objects.select_for_update().get(pk=user.pk)
        except User.DoesNotExist as exc:
            raise ValidationError("The target account no longer exists.") from exc
        if user.role == User.Role.SUPER_ADMIN:
            raise PermissionDenied("Custom roles cannot be assigned to Super Admin accounts.")

        locked_roles = list(
            CustomAccountRole.objects.select_for_update().filter(
                pk__in=[role.pk for role in roles]
            )
        )
        if len(locked_roles) != len(roles):
            raise ValidationError("One or more selected roles no longer exist.")
        if any(not role.is_active for role in locked_roles):
            raise ValidationError("Inactive roles cannot be assigned.")
        for role in locked_roles:
            if (
                role.category == CustomAccountRole.Category.MARKETPLACE
                and user.role != User.Role.USER
            ):
                raise ValidationError("Marketplace roles can only be assigned to normal user accounts.")
            if (
                role.category == CustomAccountRole.Category.OPERATIONAL
                and user.role != User.Role.ADMIN
            ):
                raise ValidationError("Operational roles can only be assigned to Admin accounts.")

        old_roles = list(user.custom_roles.all())
        old_by_id = {role.pk: role for role in old_roles}
        new_by_id = {role.pk: role for role in locked_roles}
        user.custom_roles.set(locked_roles)
        if set(old_by_id) != set(new_by_id):
            revoke_all_tokens(user)
            for role_id in sorted(set(old_by_id) - set(new_by_id), key=str):
                role = old_by_id[role_id]
                RoleAssignmentHistory.objects.create(
                    user=user,
                    role=role,
                    role_key=role.key,
                    role_name=role.name,
                    action=RoleAssignmentHistory.Action.REVOKED,
                    actor=actor,
                )
            for role_id in sorted(set(new_by_id) - set(old_by_id), key=str):
                role = new_by_id[role_id]
                RoleAssignmentHistory.objects.create(
                    user=user,
                    role=role,
                    role_key=role.key,
                    role_name=role.name,
                    action=RoleAssignmentHistory.Action.ASSIGNED,
                    actor=actor,
                )
            log_security_event(
                actor,
                "account_custom_roles_changed",
                user,
                {
                    "from": sorted(role.key for role in old_roles),
                    "to": sorted(role.key for role in locked_roles),
                },
            )
    return user


def deactivate_administrative_user(*, actor, user):
    if actor.pk == user.pk:
        raise PermissionDenied("You cannot deactivate your own account.")
    user.is_active = False
    user.save(update_fields=["is_active", "updated_at"])
    revoke_all_tokens(user)
    log_security_event(actor, "administrative_account_deactivated", user)

# Create a submission and its document records in one database transaction.
def submit_kyc(*, user, documents):
    """documents is a list of (document_type, file) pairs."""
    # Check current database proof even when a caller bypasses the HTTP permissions.
    if not User.objects.filter(pk=user.pk, email=user.email, email_verified=True).exists():
        raise PermissionDenied("Verify your email address before submitting KYC.")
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


# Verify the Google signature, audience, expiry, and verified email claim.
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



# Identify returning users by Google subject and avoid linking accounts solely by email.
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

        if user.email == email and not user.email_verified:
            user.email_verified = True
            user.save(update_fields=["email_verified", "updated_at"])
        if not user.email_verified:
            raise PermissionDenied("Verify your current email address before signing in.")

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
                email_verified=True,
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

