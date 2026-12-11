
"""Create the initial Super Admin from controlled environment variables.

Required: ADMIN_EMAIL, ADMIN_PASSWORD
Optional: ADMIN_FIRST_NAME, ADMIN_LAST_NAME

Safe to rerun: an existing Super Admin is left unchanged; an existing lower-privilege
account is never promoted implicitly.
"""

import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts import services
from apps.accounts.models import User


# Create the initial administrator from deployment environment variables.
class Command(BaseCommand):
    help = "Create the initial Super Admin from ADMIN_* environment variables."

    # Read deployment credentials and skip creating a duplicate account.
    def handle(self, *args, **options):
        email = (os.environ.get("ADMIN_EMAIL") or "").strip().lower()
        password = os.environ.get("ADMIN_PASSWORD")

        if not email or not password:
            self.stdout.write(
                "ADMIN_EMAIL / ADMIN_PASSWORD not set; skipping."
            )
            return
        try:
            validate_password(password)
        except ValidationError as exc:
            raise CommandError("ADMIN_PASSWORD does not meet the configured password policy.") from exc

        existing = User.objects.filter(email=email).first()
        if existing:
            if existing.role != User.Role.SUPER_ADMIN:
                raise CommandError(
                    "ADMIN_EMAIL belongs to an existing non-Super Admin account; "
                    "use the authenticated Super Admin management API instead."
                )
            self.stdout.write("Initial Super Admin already exists; skipping.")
            return

        user = User.objects.create_superuser(
            email=email,
            password=password,
            first_name=os.environ.get("ADMIN_FIRST_NAME", "Admin"),
            last_name=os.environ.get("ADMIN_LAST_NAME", "User"),
            email_verified=True,
        )
        services.log_security_event(None, "initial_super_admin_created", user, {"role": user.role})

        self.stdout.write(self.style.SUCCESS("Initial Super Admin created."))
