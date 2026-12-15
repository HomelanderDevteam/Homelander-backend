"""Ownership, delegation, listing content, photos, and immutable moderation history."""
import uuid

from django.conf import settings
from django.db import models
from common.models import BaseModel


class AgentAuthorization(BaseModel):
    """An owner may revoke/regrant an agent's authority without deleting its audit identity."""
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="property_authorizations")
    agent = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owner_authorizations")
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "agent"], name="unique_owner_agent_authorization"),
            models.CheckConstraint(condition=~models.Q(owner=models.F("agent")), name="property_owner_not_agent"),
        ]
        ordering = ["-created_at", "id"]


class PropertyListing(BaseModel):
    """Only services may transition publication state or change ownership/assignment."""
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PENDING = "PENDING", "Pending review"
        PUBLISHED = "PUBLISHED", "Published"
        REJECTED = "REJECTED", "Rejected"
        ARCHIVED = "ARCHIVED", "Archived"

    class Offer(models.TextChoices):
        SALE = "SALE", "For sale"
        RENT = "RENT", "For rent"

    class Kind(models.TextChoices):
        HOUSE = "HOUSE", "House"
        APARTMENT = "APARTMENT", "Apartment"
        LAND = "LAND", "Land"
        COMMERCIAL = "COMMERCIAL", "Commercial"

    class RentPeriod(models.TextChoices):
        MONTHLY = "MONTHLY", "Monthly"
        YEARLY = "YEARLY", "Yearly"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_listings")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_listings")
    agent = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="assigned_listings", null=True, blank=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    listing_type = models.CharField(max_length=4, choices=Offer.choices, default=Offer.SALE)
    property_type = models.CharField(max_length=20, choices=Kind.choices, default=Kind.HOUSE)
    price = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, choices=[("NGN", "NGN"), ("USD", "USD")], default="NGN")
    rent_period = models.CharField(max_length=10, choices=RentPeriod.choices, blank=True)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, default="Nigeria")
    bedrooms = models.PositiveSmallIntegerField(default=0)
    bathrooms = models.PositiveSmallIntegerField(default=0)
    area_sqm = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    amenities = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    rejection_reason = models.TextField(blank=True)
    archived_reason = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [models.Index(fields=["status", "listing_type", "property_type"]), models.Index(fields=["city", "state"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(price__isnull=True) | models.Q(price__gt=0), name="property_positive_price"),
            models.CheckConstraint(condition=models.Q(area_sqm__isnull=True) | models.Q(area_sqm__gt=0), name="property_positive_area"),
            models.CheckConstraint(condition=models.Q(status__in=["DRAFT", "PENDING", "PUBLISHED", "REJECTED", "ARCHIVED"]), name="property_valid_status"),
        ]


def photo_path(instance, filename):
    # Never use a client filename or share the KYC directory for publicly viewable content.
    return f"properties/{instance.listing_id}/{uuid.uuid4().hex}.jpg"


class PropertyPhoto(BaseModel):
    """Images are decoded, resized, stripped of metadata, and stored as JPEG by services."""
    listing = models.ForeignKey(PropertyListing, on_delete=models.CASCADE, related_name="photos")
    image = models.FileField(upload_to=photo_path)
    caption = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["created_at", "id"]


class PropertyReview(BaseModel):
    """Keep moderation decisions after a listing is reopened, edited, or archived."""
    listing = models.ForeignKey(PropertyListing, on_delete=models.PROTECT, related_name="reviews")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    decision = models.CharField(max_length=10, choices=[("PUBLISHED", "Published"), ("REJECTED", "Rejected"), ("ARCHIVED", "Archived")])
    reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at", "id"]
