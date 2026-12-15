"""List visibility is enforced in the database before pagination or object lookup."""
from django.db.models import Q
from apps.accounts.selectors import marketplace_users, has_marketplace_access
from .models import AgentAuthorization, PropertyListing


def with_relations(queryset, *, private=True):
    """Fetch listing content in bounded queries for both public and private serialization."""
    queryset = queryset.select_related("owner", "agent").prefetch_related("photos")
    return queryset.prefetch_related("reviews") if private else queryset


def public_listings():
    """Unpublishing or disabling an owner's eligibility removes public data immediately."""
    return with_relations(PropertyListing.objects.filter(
        status="PUBLISHED", owner__in=marketplace_users("property-owner"),
    ), private=False)


def managed_listings(user):
    """Owners retain read/archive access; agents need current eligibility and explicit consent."""
    condition = Q(owner_id=user.pk)
    if has_marketplace_access(user, "agent"):
        owner_ids = AgentAuthorization.objects.filter(agent=user, is_active=True).values("owner_id")
        condition |= Q(agent_id=user.pk, owner_id__in=owner_ids) & Q(owner__in=marketplace_users("property-owner"))
    return with_relations(PropertyListing.objects.filter(condition))
