
from django.db import IntegrityError
from django.test import TestCase

from apps.accounts.models import User


class UserModelTests(TestCase):

    def test_create_user_normalises_email_and_phone(self):
        user = User.objects.create_user(
            email="  ADA@Example.COM ",
            password="pass12345!",
            first_name="Ada",
            last_name="Obi",
            phone_number="0801 234 5678",
        )

        self.assertEqual(user.email, "ada@example.com")
        self.assertEqual(user.phone_number, "+2348012345678")
        self.assertTrue(user.check_password("pass12345!"))
        self.assertNotEqual(user.password, "pass12345!")

    def test_user_can_register_without_phone(self):
        user = User.objects.create_user(
            email="ada@example.com",
            password="pass12345!",
            first_name="Ada",
            last_name="Obi",
        )

        self.assertIsNone(user.phone_number)

    def test_email_is_required(self):
        with self.assertRaises((ValueError, IntegrityError)):
            User.objects.create_user(
                email="",
                password="pass12345!",
                first_name="Ada",
                last_name="Obi",
            )

    def test_email_must_be_unique(self):
        User.objects.create_user(
            email="ada@example.com",
            password="pass12345!",
            first_name="Ada",
            last_name="Obi",
        )

        with self.assertRaises(IntegrityError):
            User.objects.create_user(
                email="ada@example.com",
                password="pass12345!",
                first_name="Another",
                last_name="User",
            )

    def test_phone_number_must_be_unique_when_provided(self):
        User.objects.create_user(
            email="ada@example.com",
            password="pass12345!",
            first_name="Ada",
            last_name="Obi",
            phone_number="08012345678",
        )

        with self.assertRaises(IntegrityError):
            User.objects.create_user(
                email="another@example.com",
                password="pass12345!",
                first_name="Another",
                last_name="User",
                phone_number="+2348012345678",
            )

    def test_user_has_uuid_id_and_no_special_flags(self):
        user = User.objects.create_user(
            email="ada@example.com",
            password="pass12345!",
            first_name="Ada",
            last_name="Obi",
        )

        self.assertEqual(len(str(user.id)), 36)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.is_active)

    def test_create_superuser(self):
        admin = User.objects.create_superuser(
            email="admin@example.com",
            password="pass12345!",
            first_name="Admin",
            last_name="User",
        )

        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)

    def test_get_by_natural_key_uses_email(self):
        user = User.objects.create_user(
            email="ada@example.com",
            password="pass12345!",
            first_name="Ada",
            last_name="Obi",
        )

        self.assertEqual(
            User.objects.get_by_natural_key("ADA@Example.COM"),
            user,
        )
