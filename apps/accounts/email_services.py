"""Expiring, purpose-specific email links; token consumption locks the account row."""
import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework.exceptions import ValidationError

from .models import User

logger = logging.getLogger(__name__)


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    # Separate signing purpose prevents reset tokens from verifying an email.
    key_salt = "homelander.email_verification"

    def _make_hash_value(self, user, timestamp):
        # Changing email/password or verifying the address invalidates this link.
        return f"{user.pk}:{user.email}:{user.email_verified}:{user.password}:{timestamp}"


verification_tokens = EmailVerificationTokenGenerator()


def _send_link(user, *, verification):
    """Use trusted configured frontend URLs, never request-supplied redirect hosts."""
    generator = verification_tokens if verification else default_token_generator
    base = settings.EMAIL_VERIFICATION_URL if verification else settings.PASSWORD_RESET_URL
    query = urlencode({"uid": urlsafe_base64_encode(force_bytes(user.pk)),
                       "token": generator.make_token(user)})
    link = base + ("&" if "?" in base else "?") + query
    subject = "Verify your HomeLander email" if verification else "Reset your HomeLander password"
    body = (f"{subject}:\n\n{link}\n\n"
            f"This link expires in {settings.PASSWORD_RESET_TIMEOUT // 60} minutes. "
            "If you did not request this email, you can ignore it.")
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False)
    except Exception:
        # Do not expose provider errors, recipient addresses, or tokens to API clients/logs.
        logger.error("Account email delivery failed; check the email provider configuration.")


def send_verification_email(user):
    """Resend is safe for accounts that already verified or have been disabled."""
    if user.is_active and not user.email_verified:
        _send_link(user, verification=True)


def request_password_reset(email):
    """The HTTP response is identical for known and unknown email addresses."""
    user = User.objects.filter(email=email.strip().lower(), is_active=True).first()
    # Google-only accounts must keep using Google rather than silently adding a password.
    if user and user.has_usable_password():
        _send_link(user, verification=False)


def _locked_user(uid):
    """Decode untrusted identifiers and use one generic error for unusable links."""
    try:
        user_id = urlsafe_base64_decode(uid).decode()
        return User.objects.select_for_update().get(pk=user_id, is_active=True)
    except (ValueError, UnicodeDecodeError, DjangoValidationError, User.DoesNotExist):
        raise ValidationError({"token": "Invalid or expired link."})


@transaction.atomic
def verify_email(*, uid, token):
    """Consume verification once; serialize concurrent confirmations on PostgreSQL."""
    user = _locked_user(uid)
    if user.email_verified or not verification_tokens.check_token(user, token):
        raise ValidationError({"token": "Invalid or expired link."})
    user.email_verified = True
    user.save(update_fields=["email_verified", "updated_at"])
    # Both API route spellings share the same audit event and single-use state change.
    from .services import log_security_event
    log_security_event(None, "email_verified", user)
    return user


@transaction.atomic
def reset_password(*, uid, token, new_password, new_password_confirm):
    """Validate the token and password before revoking sessions; never log in via reset."""
    user = _locked_user(uid)
    if not user.has_usable_password() or not default_token_generator.check_token(user, token):
        raise ValidationError({"token": "Invalid or expired link."})
    if new_password != new_password_confirm:
        raise ValidationError({"new_password_confirm": "Passwords do not match."})
    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as exc:
        raise ValidationError({"new_password": list(exc.messages)})
    user.set_password(new_password)
    user.save(update_fields=["password", "updated_at"])
    # Password claims revoke access tokens; blacklist all outstanding refresh tokens too.
    from .services import revoke_all_tokens, log_security_event
    revoke_all_tokens(user)
    log_security_event(None, "password_reset", user)
