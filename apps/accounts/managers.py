# Account creation defaults and email lookup normalization.

from django.contrib.auth.base_user import BaseUserManager


# Create accounts with normalized email addresses and explicit privilege defaults.
class UserManager(BaseUserManager):
    use_in_migrations = True

    # Normalize the identifier used by Django authentication lookups.
    def get_by_natural_key(self, username):
        email = (username or "").strip().lower()
        return self.get(email=email)

    # Hash a supplied password, or disable password login for accounts without one.
    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("An email address must be provided.")

        email = self.normalize_email(email).strip().lower()

        user = self.model(
            email=email,
            **extra_fields,
        )

        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()

        user.save(using=self._db)
        return user

    # Default ordinary accounts to having no staff or superuser privileges.
    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        if extra_fields["is_superuser"]:
            extra_fields.setdefault("role", self.model.Role.SUPER_ADMIN)
        elif extra_fields["is_staff"]:
            extra_fields.setdefault("role", self.model.Role.ADMIN)
        else:
            extra_fields.setdefault("role", self.model.Role.USER)

        return self._create_user(email, password, **extra_fields)

    # Require both staff and superuser flags for administrator creation.
    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("role", self.model.Role.SUPER_ADMIN)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("role") != self.model.Role.SUPER_ADMIN:
            raise ValueError("Superuser role must be SUPER_ADMIN.")
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")

        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self._create_user(email, password, **extra_fields)
