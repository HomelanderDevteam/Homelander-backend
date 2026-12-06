# Regression coverage for test_models.
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase

from apps.accounts.models import User


# Regression checks for UserModelTests using isolated test fixtures.
class UserModelTests(TestCase):
    # Verify that create user normalises phone and email.
    def test_create_user_normalises_phone_and_email(self):
        user = User.objects.create_user(phone_number="0801 234 5678", password="pass12345!", first_name="Ada", last_name="Obi",
                                        email="  ADA@Example.COM ")
        self.assertEqual(user.phone_number, "+2348012345678")
        self.assertEqual(user.email, "ada@example.com")
        self.assertTrue(user.check_password("pass12345!"))
        self.assertNotEqual(user.password, "pass12345!")  # stored scrambled

    # Verify that user has uuid id and no special flags.
    def test_user_has_uuid_id_and_no_special_flags(self):
        user = User.objects.create_user("ada@example.com", "pass12345!", first_name="A", last_name="B")
        self.assertEqual(len(str(user.id)), 36)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.is_active)

    # Verify that multiple users can skip phone.
    def test_multiple_users_can_skip_phone(self):
        # Optional unique phone values use NULL rather than a shared empty string.
        User.objects.create_user("a@example.com", "pass12345!")
        second = User.objects.create_user("b@example.com", "pass12345!")
        self.assertIsNone(second.phone_number)

    # Verify that phone number must be unique.
    def test_phone_number_must_be_unique(self):
        User.objects.create_user("ada@example.com", "pass12345!", phone_number="08012345678", first_name="A", last_name="B")
        with self.assertRaises(IntegrityError):
            User.objects.create_user("other@example.com", phone_number="+2348012345678", password= "pass12345!", first_name="C", last_name="D")

    # Verify that email is required and phone must be valid.
    def test_email_is_required_and_phone_must_be_valid(self):
        with self.assertRaises(ValueError):
            User.objects.create_user("", "pass12345!")
        with self.assertRaises(ValidationError):
            User.objects.create_user("a@example.com", "pass12345!", phone_number="12")

    # Verify that create superuser.
    def test_create_superuser(self):
        admin = User.objects.create_superuser("admin@example.com", "pass12345!", first_name="A", last_name="B")
        self.assertTrue(admin.is_staff and admin.is_superuser)

    # Verify that get by natural key normalizes email.
    def test_get_by_natural_key_normalizes_email(self):
        user = User.objects.create_user("ada@example.com", "pass12345!", first_name="A", last_name="B")
        self.assertEqual(User.objects.get_by_natural_key(" ADA@Example.com "), user)
