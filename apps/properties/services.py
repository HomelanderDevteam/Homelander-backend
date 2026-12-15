"""All mutation paths recheck ownership, live eligibility, consent, and state under locks."""
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from apps.accounts.selectors import has_marketplace_access
from apps.accounts.services import log_security_event
from .models import AgentAuthorization, PropertyListing, PropertyPhoto, PropertyReview
from .permissions import staff_can

# Keep internal callers from accidentally creating listings with a client-chosen status.
CONTENT_FIELDS = {"title", "description", "listing_type", "property_type", "price", "currency", "rent_period",
                  "address", "city", "state", "country", "bedrooms", "bathrooms", "area_sqm", "amenities"}


class ListingConflict(APIException):
    status_code = 409
    default_detail = "This operation is not allowed in the listing's current state."


def _actor(user):
    """Internal callers receive the same active-account checks as the JWT API."""
    current = get_user_model().objects.filter(pk=user.pk, is_active=True, email_verified=True).first()
    if current is None:
        raise PermissionDenied("An active, email-verified account is required.")
    return current


def _eligible(user, role):
    if not has_marketplace_access(user, role):
        raise PermissionDenied(f"Approved KYC and an active {role} marketplace role are required.")


def _authorization(owner, agent):
    """Consent and both marketplace roles must remain valid for every delegated write."""
    _eligible(owner, "property-owner")
    _eligible(agent, "agent")
    if owner.pk == agent.pk or not AgentAuthorization.objects.filter(owner=owner, agent=agent, is_active=True).exists():
        raise PermissionDenied("The owner must authorize this agent first.")


def _managed(user, listing_id, *, editing=False):
    """Do not reveal unrelated private records, even when their UUID is known."""
    listing = get_object_or_404(PropertyListing.objects.select_for_update().select_related("owner", "agent"), pk=listing_id)
    if user.pk != listing.owner_id:
        if user.pk != listing.agent_id:
            from rest_framework.exceptions import NotFound
            raise NotFound("Listing not found.")
        _authorization(listing.owner, user)
    elif editing:
        _eligible(user, "property-owner")
    return listing


def _editable(listing):
    if listing.status not in ["DRAFT", "REJECTED"]:
        raise ListingConflict("Only draft or rejected listings can be edited. Archive and reopen published listings first.")


def _event(actor, action, listing):
    # Keep property content out of account security logs; link by record identity only.
    log_security_event(actor, action, listing.owner, {"listing_id": str(listing.pk)})


@transaction.atomic
def authorize_agent(*, actor, agent_id):
    """Only the owner may grant/regrant authority; an agent cannot authorize themselves."""
    owner = _actor(actor)
    _eligible(owner, "property-owner")
    agent = get_object_or_404(get_user_model(), pk=agent_id)
    _eligible(agent, "agent")
    if agent.pk == owner.pk:
        raise ValidationError({"agent_id": "Choose a different account."})
    # Serialize creation/regrant for the same owner; the unique constraint is a backstop.
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    grant, _ = AgentAuthorization.objects.update_or_create(owner=owner, agent=agent, defaults={"is_active": True})
    log_security_event(owner, "property_agent_authorized", agent, {"authorization_id": str(grant.pk)})
    return grant


@transaction.atomic
def revoke_authorization(*, actor, authorization_id):
    """Existing properties remain owned by the owner; all delegated access ends immediately."""
    owner = _actor(actor)
    grant = get_object_or_404(AgentAuthorization.objects.select_for_update(), pk=authorization_id, owner=owner)
    grant.is_active = False
    grant.save(update_fields=["is_active", "updated_at"])
    log_security_event(owner, "property_agent_revoked", grant.agent, {"authorization_id": str(grant.pk)})


@transaction.atomic
def create_listing(*, actor, fields):
    """An agent chooses an owner who already authorized them; owner/creator IDs are immutable."""
    actor = _actor(actor)
    fields = dict(fields)
    owner_id = fields.pop("owner_id", actor.pk)
    agent_id = fields.pop("agent_id", None)
    if set(fields) - CONTENT_FIELDS:
        raise ValidationError("Unsupported listing fields.")
    owner = get_object_or_404(get_user_model(), pk=owner_id)
    _eligible(owner, "property-owner")
    agent = None
    if owner.pk != actor.pk:
        _authorization(owner, actor)
        if agent_id is not None and agent_id != actor.pk:
            raise PermissionDenied("Agents may create only their own delegated listings.")
        agent = actor
    elif agent_id is not None:
        agent = get_object_or_404(get_user_model(), pk=agent_id)
        _authorization(owner, agent)
    listing = PropertyListing.objects.create(owner=owner, created_by=actor, agent=agent, **fields)
    _event(actor, "property_draft_created", listing)
    return listing


@transaction.atomic
def update_listing(*, actor, listing_id, fields):
    actor = _actor(actor)
    listing = _managed(actor, listing_id, editing=True)
    _editable(listing)
    if "owner_id" in fields or "agent_id" in fields:
        raise ValidationError("Ownership cannot change. Use the agent-assignment endpoint for delegation.")
    # Explicit allow-list prevents accidental internal callers from setting moderation fields.
    if set(fields) - CONTENT_FIELDS:
        raise ValidationError("Unsupported listing fields.")
    for key, value in fields.items():
        setattr(listing, key, value)
    listing.save()
    _event(actor, "property_draft_updated", listing)
    return listing


@transaction.atomic
def assign_agent(*, actor, listing_id, agent_id):
    """An owner controls assignment independently of content edits or publication state."""
    owner = _actor(actor)
    listing = get_object_or_404(PropertyListing.objects.select_for_update(), pk=listing_id, owner=owner)
    _eligible(owner, "property-owner")
    agent = None
    if agent_id is not None:
        agent = get_object_or_404(get_user_model(), pk=agent_id)
        _authorization(owner, agent)
    listing.agent = agent
    listing.save(update_fields=["agent", "updated_at"])
    _event(owner, "property_agent_assigned", listing)
    return listing


def _complete(listing):
    """Drafts may be incomplete; submission and approval both require ready-to-publish content."""
    missing = {field: "This field is required before submission." for field in
               ["title", "description", "address", "city", "state", "country"] if not getattr(listing, field).strip()}
    if listing.price is None or listing.price <= 0:
        missing["price"] = "A positive price is required."
    if listing.listing_type == "RENT" and not listing.rent_period:
        missing["rent_period"] = "Choose MONTHLY or YEARLY for rent."
    if listing.listing_type == "SALE" and listing.rent_period:
        missing["rent_period"] = "Sale listings must use an empty rent_period."
    if not listing.photos.exists():
        missing["photos"] = "Upload at least one photo before submission."
    if missing:
        raise ValidationError(missing)


@transaction.atomic
def submit_listing(*, actor, listing_id):
    actor = _actor(actor)
    listing = _managed(actor, listing_id, editing=True)
    _editable(listing)
    _eligible(listing.owner, "property-owner")
    if listing.agent_id:
        _authorization(listing.owner, listing.agent)
    _complete(listing)
    listing.status = "PENDING"
    listing.submitted_at = timezone.now()
    listing.rejection_reason = ""
    listing.save(update_fields=["status", "submitted_at", "rejection_reason", "updated_at"])
    _event(actor, "property_submitted", listing)
    return listing


@transaction.atomic
def archive_listing(*, actor, listing_id, staff=False, reason=""):
    actor = _actor(actor)
    if staff:
        _require_staff(actor, "archive")
        listing = get_object_or_404(PropertyListing.objects.select_for_update(), pk=listing_id)
        if not reason.strip():
            raise ValidationError({"reason": "Give a reason for staff archival."})
    else:
        listing = _managed(actor, listing_id)
    if listing.status != "ARCHIVED":
        listing.status = "ARCHIVED"
        listing.archived_reason = reason
        listing.save(update_fields=["status", "archived_reason", "updated_at"])
        if staff:
            PropertyReview.objects.create(listing=listing, reviewer=actor, decision="ARCHIVED", reason=reason)
        _event(actor, "property_archived", listing)
    return listing


@transaction.atomic
def reopen_listing(*, actor, listing_id):
    actor = _actor(actor)
    listing = _managed(actor, listing_id, editing=True)
    if listing.status != "ARCHIVED":
        raise ListingConflict("Only archived listings can be reopened.")
    listing.status = "DRAFT"
    listing.published_at = None
    listing.submitted_at = None
    listing.reviewed_at = None
    listing.rejection_reason = ""
    listing.archived_reason = ""
    listing.save()
    _event(actor, "property_reopened", listing)
    return listing


def _require_staff(actor, scope):
    if not staff_can(actor, "view") or not staff_can(actor, scope):
        raise PermissionDenied("The required property-management permission is missing.")


@transaction.atomic
def review_listing(*, actor, listing_id, decision, reason=""):
    """No author can self-publish, and each review rechecks the owner's live eligibility."""
    actor = _actor(actor)
    if decision not in ["APPROVED", "REJECTED"]:
        raise ValidationError({"decision": "Choose APPROVED or REJECTED."})
    _require_staff(actor, "approve" if decision == "APPROVED" else "reject")
    listing = get_object_or_404(PropertyListing.objects.select_for_update().select_related("owner"), pk=listing_id)
    if actor.pk in [listing.owner_id, listing.agent_id, listing.created_by_id]:
        raise PermissionDenied("You cannot review your own or represented property.")
    if listing.status != "PENDING":
        raise ListingConflict("Only pending listings can be reviewed.")
    if decision == "APPROVED":
        _eligible(listing.owner, "property-owner")
        if listing.agent_id:
            # A revoked delegation cannot be used to publish a pending agent-managed listing.
            _authorization(listing.owner, listing.agent)
        _complete(listing)
        listing.status = "PUBLISHED"
        listing.published_at = timezone.now()
        listing.rejection_reason = ""
    else:
        if not reason.strip():
            raise ValidationError({"reason": "Give a reason for rejection."})
        listing.status = "REJECTED"
        listing.rejection_reason = reason.strip()
    listing.reviewed_at = timezone.now()
    listing.save()
    PropertyReview.objects.create(listing=listing, reviewer=actor, decision=listing.status, reason=listing.rejection_reason)
    _event(actor, "property_reviewed", listing)
    return listing


def _sanitized_image(upload):
    """Limit decoded pixels and re-encode images to remove filenames, metadata, and hidden payloads."""
    try:
        if upload.size > 5 * 1024 * 1024:
            raise ValueError("Image is too large.")
        upload.seek(0)
        with Image.open(upload) as source:
            if source.format not in ["JPEG", "PNG"] or source.width * source.height > 20_000_000:
                raise ValueError("Unsupported image format or excessive pixel count.")
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((2400, 2400))
            output = BytesIO()
            image.save(output, format="JPEG", quality=85, optimize=True)
        return ContentFile(output.getvalue(), name="photo.jpg")
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValidationError({"image": "Upload a readable JPG or PNG, at most 5 MB and 20 megapixels."}) from exc


@transaction.atomic
def add_photo(*, actor, listing_id, image, caption=""):
    actor = _actor(actor)
    listing = _managed(actor, listing_id, editing=True)
    _editable(listing)
    if listing.photos.count() >= 10:
        raise ValidationError({"image": "A listing may have at most ten photos."})
    photo = PropertyPhoto(listing=listing, caption=caption)
    try:
        photo.image.save("photo.jpg", _sanitized_image(image), save=False)
        photo.save()
        _event(actor, "property_photo_added", listing)
    except Exception:
        # Database rollback alone cannot remove a file already written to persistent storage.
        if photo.image.name and photo.image._committed:
            photo.image.delete(save=False)
        raise
    return photo


@transaction.atomic
def delete_photo(*, actor, listing_id, photo_id):
    actor = _actor(actor)
    listing = _managed(actor, listing_id, editing=True)
    _editable(listing)
    photo = get_object_or_404(PropertyPhoto, pk=photo_id, listing=listing)
    storage, name = photo.image.storage, photo.image.name
    photo.delete()
    # Remove bytes only after the database change is committed successfully.
    transaction.on_commit(lambda: storage.delete(name))
    _event(actor, "property_photo_removed", listing)
