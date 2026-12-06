# Database records and constraints owned by this feature.
import uuid

from django.db import models
from django.utils import timezone


# Unique email signup with optional contact and interest information.
class WaitlistEntry(models.Model):
    # Optional signup interest used by staff to segment the waitlist.
    class Interest(models.TextChoices):  # optional field, remove it if your team doesn't want it
        BUYER = "BUYER", "Buyer"
        OWNER = "OWNER", "Property owner"
        AGENT = "AGENT", "Agent"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(max_length=255, unique=True)
    full_name = models.CharField(max_length=200, blank=True)
    phone_number = models.CharField(max_length=20, blank=True)
    interested_as = models.CharField(max_length=20, choices=Interest.choices, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    # Configure WaitlistEntry fields, database options, or serializer exposure.
    class Meta:
        db_table = "waitlist_entries"
        ordering = ["-created_at"]

    # Provide a readable label for staff screens and Django object displays.
    def __str__(self):
        return self.email