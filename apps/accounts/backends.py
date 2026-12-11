# Email authentication for Django sessions and the staff admin.
from django.contrib.auth.backends import ModelBackend

from common.phone import normalize_phone

from .models import User


# Authenticate email credentials for Django session login.
class IdentifierBackend(ModelBackend):
    """Authenticate users using email and password."""

    # Check normalized email credentials and refuse inactive accounts.
    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = username or kwargs.get("email")
        if not identifier or password is None:
            return None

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
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user

        return None