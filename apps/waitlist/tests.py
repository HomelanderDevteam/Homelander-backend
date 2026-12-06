"""Public signup must be idempotent without exposing existing memberships."""
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from .models import WaitlistEntry


# Regression checks for WaitlistTests using isolated test fixtures.
class WaitlistTests(TestCase):
    # Verify that repeated signup has same response and one record.
    def test_repeated_signup_has_same_response_and_one_record(self):
        cache.clear()
        client = APIClient()
        first = client.post("/api/v1/waitlist/", {"email": "ADA@example.com"})
        second = client.post("/api/v1/waitlist/", {"email": "ada@example.com"})
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(first.data, second.data)
        self.assertEqual(WaitlistEntry.objects.count(), 1)
