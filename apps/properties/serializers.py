"""Separate public marketing data from private ownership, moderation, and write fields."""
from decimal import Decimal
from rest_framework import serializers
from .models import AgentAuthorization, PropertyListing, PropertyPhoto, PropertyReview


class ListingWriteSerializer(serializers.ModelSerializer):
    # Ownership is accepted only for creation; services verify the owner-to-agent authorization.
    owner_id = serializers.UUIDField(required=False, write_only=True)
    agent_id = serializers.UUIDField(required=False, allow_null=True, write_only=True)
    price = serializers.DecimalField(max_digits=16, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True)
    area_sqm = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True)
    bedrooms = serializers.IntegerField(min_value=0, max_value=100, required=False)
    bathrooms = serializers.IntegerField(min_value=0, max_value=100, required=False)
    amenities = serializers.ListField(child=serializers.CharField(max_length=50), max_length=30, required=False, allow_empty=True)

    class Meta:
        model = PropertyListing
        fields = ["owner_id", "agent_id", "title", "description", "listing_type", "property_type", "price", "currency",
                  "rent_period", "address", "city", "state", "country", "bedrooms", "bathrooms", "area_sqm", "amenities"]
        extra_kwargs = {"description": {"max_length": 10000}}

    def validate(self, attrs):
        """Changing an offer type must not leave a sale carrying a rental billing period."""
        offer = attrs.get("listing_type", getattr(self.instance, "listing_type", "SALE"))
        period = attrs.get("rent_period", getattr(self.instance, "rent_period", ""))
        if offer == "SALE" and period:
            raise serializers.ValidationError({"rent_period": "Sale listings must use an empty rent_period."})
        if "amenities" in attrs:
            attrs["amenities"] = list(dict.fromkeys(attrs["amenities"]))
        return attrs


class PhotoUploadSerializer(serializers.Serializer):
    image = serializers.ImageField()
    caption = serializers.CharField(max_length=200, required=False, allow_blank=True)

    def validate_image(self, value):
        """Bound uploads before services decode and sanitize their full pixel content."""
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Photos must be 5 MB or smaller.")
        return value


class PhotoSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = PropertyPhoto
        fields = ["id", "caption", "url"]

    def get_url(self, obj) -> str:
        """Publish API routes, never raw private storage paths or KYC media paths."""
        mode = self.context.get("mode", "public")
        if mode == "public":
            path = f"/api/v1/properties/media/{obj.pk}/"
        else:
            segment = "staff" if mode == "staff" else "my"
            path = f"/api/v1/properties/{segment}/{obj.listing_id}/photos/{obj.pk}/file/"
        request = self.context.get("request")
        return request.build_absolute_uri(path) if request else path


class PublicListingSerializer(serializers.ModelSerializer):
    photos = PhotoSerializer(many=True, read_only=True)

    class Meta:
        model = PropertyListing
        # Exact addresses are private; public browsing exposes only city/state/country.
        fields = ["id", "title", "description", "listing_type", "property_type", "price", "currency", "rent_period",
                  "city", "state", "country", "bedrooms", "bathrooms", "area_sqm", "amenities", "photos", "published_at"]


class ReviewSerializer(serializers.ModelSerializer):
    class Meta:
        model = PropertyReview
        fields = ["id", "decision", "reason", "created_at"]


class PrivateListingSerializer(PublicListingSerializer):
    owner_id = serializers.UUIDField(read_only=True)
    agent_id = serializers.UUIDField(read_only=True, allow_null=True)
    created_by_id = serializers.UUIDField(read_only=True)
    reviews = ReviewSerializer(many=True, read_only=True)

    class Meta(PublicListingSerializer.Meta):
        fields = [*PublicListingSerializer.Meta.fields, "owner_id", "agent_id", "created_by_id", "address", "status",
                  "rejection_reason", "archived_reason", "submitted_at", "reviewed_at", "created_at", "updated_at", "reviews"]


class AuthorizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentAuthorization
        fields = ["id", "owner_id", "agent_id", "is_active", "created_at", "updated_at"]
        read_only_fields = fields


class AgentIdSerializer(serializers.Serializer):
    agent_id = serializers.UUIDField(allow_null=True)


class AuthorizationCreateSerializer(serializers.Serializer):
    agent_id = serializers.UUIDField()


class ListingReviewSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["APPROVED", "REJECTED"])
    reason = serializers.CharField(required=False, allow_blank=True, max_length=2000)

    def validate(self, attrs):
        if attrs["decision"] == "REJECTED" and not attrs.get("reason", "").strip():
            raise serializers.ValidationError({"reason": "A reason is required for rejection."})
        return attrs


class ArchiveReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=2000)


class ListingFilterSerializer(serializers.Serializer):
    """Validate query parameters rather than passing untrusted strings to ORM lookups."""
    listing_type = serializers.ChoiceField(choices=PropertyListing.Offer.choices, required=False)
    property_type = serializers.ChoiceField(choices=PropertyListing.Kind.choices, required=False)
    currency = serializers.ChoiceField(choices=["NGN", "USD"], required=False)
    city = serializers.CharField(max_length=100, required=False)
    state = serializers.CharField(max_length=100, required=False)
    country = serializers.CharField(max_length=100, required=False)
    min_price = serializers.DecimalField(max_digits=16, decimal_places=2, min_value=0, required=False)
    max_price = serializers.DecimalField(max_digits=16, decimal_places=2, min_value=0, required=False)
    min_bedrooms = serializers.IntegerField(min_value=0, required=False)
    search = serializers.CharField(max_length=200, required=False)
    ordering = serializers.ChoiceField(choices=["newest", "price", "-price"], required=False, default="newest")

    def validate(self, attrs):
        if attrs.get("min_price", 0) > attrs.get("max_price", Decimal("99999999999999.99")):
            raise serializers.ValidationError("min_price must not exceed max_price.")
        if ("min_price" in attrs or "max_price" in attrs or attrs["ordering"] in ["price", "-price"]) and "currency" not in attrs:
            raise serializers.ValidationError({"currency": "Select a currency when filtering or sorting prices."})
        return attrs
