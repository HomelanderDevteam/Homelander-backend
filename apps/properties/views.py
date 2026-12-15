"""Public browsing is separate from private management and scoped staff moderation."""
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from drf_spectacular.types import OpenApiTypes
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import HasVerifiedEmail
from . import selectors, services
from .models import AgentAuthorization, PropertyListing, PropertyPhoto
from .permissions import IsPropertyStaff
from .serializers import (
    AgentIdSerializer, AuthorizationCreateSerializer, AuthorizationSerializer, ArchiveReasonSerializer,
    ListingFilterSerializer, ListingReviewSerializer, ListingWriteSerializer, PhotoSerializer,
    PhotoUploadSerializer, PrivateListingSerializer, PublicListingSerializer,
)


class ListingPagination(PageNumberPagination):
    """All collection endpoints have stable pagination and bounded response sizes."""
    page_size = 20


class PropertyAPIView(APIView):
    permission_classes = [IsAuthenticated, HasVerifiedEmail]
    output_mode = "my"
    # Advertise the runtime paginator so OpenAPI shows count/next/previous/results accurately.
    pagination_class = ListingPagination

    def serialize(self, listing):
        return PrivateListingSerializer(listing, context={"request": self.request, "mode": self.output_mode}).data

    def collection(self, queryset, serializer):
        page = ListingPagination()
        objects = page.paginate_queryset(queryset, self.request, view=self)
        data = serializer(objects, many=True, context={"request": self.request, "mode": self.output_mode}).data
        return page.get_paginated_response(data)

    def private_object(self, pk):
        return get_object_or_404(selectors.managed_listings(self.request.user), pk=pk)


def _status_filter(queryset, request, default=None):
    """Reject misspelled states instead of silently hiding a client's filtering mistake."""
    value = request.query_params.get("status", default)
    if value:
        if value not in PropertyListing.Status.values:
            raise ValidationError({"status": "Choose DRAFT, PENDING, PUBLISHED, REJECTED, or ARCHIVED."})
        queryset = queryset.filter(status=value)
    return queryset


class PublicListingListView(PropertyAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    output_mode = "public"

    @extend_schema(parameters=[ListingFilterSerializer], responses={200: PublicListingSerializer(many=True)}, tags=["Properties"], summary="Browse published properties")
    def get(self, request):
        query = ListingFilterSerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        fields = dict(query.validated_data)
        queryset = selectors.public_listings()
        for name in ["listing_type", "property_type", "currency"]:
            if name in fields:
                queryset = queryset.filter(**{name: fields[name]})
        for name in ["city", "state", "country"]:
            if name in fields:
                queryset = queryset.filter(**{name + "__iexact": fields[name]})
        for name, lookup in [("min_price", "price__gte"), ("max_price", "price__lte"), ("min_bedrooms", "bedrooms__gte")]:
            if name in fields:
                queryset = queryset.filter(**{lookup: fields[name]})
        if "search" in fields:
            text = fields["search"]
            queryset = queryset.filter(Q(title__icontains=text) | Q(description__icontains=text) | Q(city__icontains=text))
        order = {"newest": "-published_at", "price": "price", "-price": "-price"}[fields["ordering"]]
        return self.collection(queryset.order_by(order, "id"), PublicListingSerializer)


class PublicListingDetailView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(responses={200: PublicListingSerializer}, tags=["Properties"], summary="View a published property")
    def get(self, request, pk):
        listing = get_object_or_404(selectors.public_listings(), pk=pk)
        return Response(PublicListingSerializer(listing, context={"request": request, "mode": "public"}).data)


class MyListingsView(PropertyAPIView):
    @extend_schema(parameters=[OpenApiParameter("status", str)], responses={200: PrivateListingSerializer(many=True)}, tags=["My Properties"], summary="List owned and authorized assigned properties")
    def get(self, request):
        queryset = _status_filter(selectors.managed_listings(request.user), request)
        return self.collection(queryset, PrivateListingSerializer)

    @extend_schema(request=ListingWriteSerializer, responses={201: PrivateListingSerializer}, tags=["My Properties"], summary="Create a private property draft")
    def post(self, request):
        serializer = ListingWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = services.create_listing(actor=request.user, fields=serializer.validated_data)
        return Response(self.serialize(listing), status=status.HTTP_201_CREATED)


class MyListingDetailView(PropertyAPIView):
    @extend_schema(responses={200: PrivateListingSerializer}, tags=["My Properties"], summary="View a managed property's private details")
    def get(self, request, pk):
        return Response(self.serialize(self.private_object(pk)))

    @extend_schema(request=ListingWriteSerializer, responses={200: PrivateListingSerializer}, tags=["My Properties"], summary="Edit a draft or rejected property")
    def patch(self, request, pk):
        listing = self.private_object(pk)
        serializer = ListingWriteSerializer(listing, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        listing = services.update_listing(actor=request.user, listing_id=pk, fields=serializer.validated_data)
        return Response(self.serialize(listing))

    @extend_schema(responses={204: None}, tags=["My Properties"], summary="Archive a property without deleting its history")
    def delete(self, request, pk):
        self.private_object(pk)
        services.archive_listing(actor=request.user, listing_id=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ListingSubmitView(PropertyAPIView):
    @extend_schema(request=None, responses={200: PrivateListingSerializer}, tags=["My Properties"], summary="Submit a complete draft for staff review")
    def post(self, request, pk):
        self.private_object(pk)
        return Response(self.serialize(services.submit_listing(actor=request.user, listing_id=pk)))


class ListingReopenView(PropertyAPIView):
    @extend_schema(request=None, responses={200: PrivateListingSerializer}, tags=["My Properties"], summary="Reopen an archived property as an unpublished draft")
    def post(self, request, pk):
        self.private_object(pk)
        return Response(self.serialize(services.reopen_listing(actor=request.user, listing_id=pk)))


class ListingAgentView(PropertyAPIView):
    @extend_schema(request=AgentIdSerializer, responses={200: PrivateListingSerializer}, tags=["My Properties"], summary="Owner assigns or removes an authorized listing agent")
    def post(self, request, pk):
        data = AgentIdSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        listing = services.assign_agent(actor=request.user, listing_id=pk, **data.validated_data)
        return Response(self.serialize(listing))


class AuthorizationsView(PropertyAPIView):
    @extend_schema(responses={200: AuthorizationSerializer(many=True)}, tags=["Agent Authorizations"], summary="List authorizations granted by or to me")
    def get(self, request):
        queryset = AgentAuthorization.objects.filter(Q(owner=request.user) | Q(agent=request.user))
        return self.collection(queryset, AuthorizationSerializer)

    @extend_schema(request=AuthorizationCreateSerializer, responses={200: AuthorizationSerializer}, tags=["Agent Authorizations"], summary="Owner authorizes or reauthorizes an approved agent")
    def post(self, request):
        data = AuthorizationCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        grant = services.authorize_agent(actor=request.user, **data.validated_data)
        return Response(AuthorizationSerializer(grant).data)


class AuthorizationRevokeView(PropertyAPIView):
    @extend_schema(responses={204: None}, tags=["Agent Authorizations"], summary="Owner revokes an agent's delegated access")
    def delete(self, request, pk):
        services.revoke_authorization(actor=request.user, authorization_id=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PhotoUploadView(PropertyAPIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "property_upload"

    @extend_schema(request={"multipart/form-data": PhotoUploadSerializer}, responses={201: PhotoSerializer}, tags=["Property Photos"], summary="Add a sanitized photo to a draft or rejected listing")
    def post(self, request, pk):
        self.private_object(pk)
        data = PhotoUploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        photo = services.add_photo(actor=request.user, listing_id=pk, **data.validated_data)
        return Response(PhotoSerializer(photo, context={"request": request, "mode": "my"}).data, status=201)


class PhotoDeleteView(PropertyAPIView):
    @extend_schema(responses={204: None}, tags=["Property Photos"], summary="Remove a photo from an editable listing")
    def delete(self, request, pk, photo_id):
        self.private_object(pk)
        services.delete_photo(actor=request.user, listing_id=pk, photo_id=photo_id)
        return Response(status=204)


def _image_response(photo):
    """No raw MEDIA_URL exists; every byte request rechecks listing visibility."""
    try:
        stream = photo.image.open("rb")
    except FileNotFoundError:
        raise NotFound("Photo is unavailable.")
    response = FileResponse(stream, content_type="image/jpeg")
    # Do not allow shared caches to keep serving images after archival/revocation.
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class PublicPhotoView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(responses={(200, "image/jpeg"): OpenApiTypes.BINARY}, tags=["Property Photos"], summary="Read a published property's photo")
    def get(self, request, photo_id):
        photo = get_object_or_404(PropertyPhoto, pk=photo_id, listing__in=selectors.public_listings())
        return _image_response(photo)


class PrivatePhotoView(PropertyAPIView):
    @extend_schema(responses={(200, "image/jpeg"): OpenApiTypes.BINARY}, tags=["Property Photos"], summary="Preview a managed property's private photo")
    def get(self, request, pk, photo_id):
        listing = self.private_object(pk)
        return _image_response(get_object_or_404(PropertyPhoto, pk=photo_id, listing=listing))


class StaffPropertyView(PropertyAPIView):
    permission_classes = [IsPropertyStaff]
    property_scope = "view"
    output_mode = "staff"


class StaffListingListView(StaffPropertyView):
    @extend_schema(parameters=[OpenApiParameter("status", str)], responses={200: PrivateListingSerializer(many=True)}, tags=["Property Moderation"], summary="List property submissions; pending by default")
    def get(self, request):
        queryset = _status_filter(selectors.with_relations(PropertyListing.objects.all()), request, default="PENDING")
        return self.collection(queryset, PrivateListingSerializer)


class StaffListingDetailView(StaffPropertyView):
    @extend_schema(responses={200: PrivateListingSerializer}, tags=["Property Moderation"], summary="Inspect private property details and review history")
    def get(self, request, pk):
        return Response(self.serialize(get_object_or_404(selectors.with_relations(PropertyListing.objects.all()), pk=pk)))


class StaffReviewView(StaffPropertyView):
    @extend_schema(request=ListingReviewSerializer, responses={200: PrivateListingSerializer}, tags=["Property Moderation"], summary="Approve publication or reject a pending property")
    def post(self, request, pk):
        data = ListingReviewSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        listing = services.review_listing(actor=request.user, listing_id=pk, **data.validated_data)
        return Response(self.serialize(listing))


class StaffArchiveView(StaffPropertyView):
    @extend_schema(request=ArchiveReasonSerializer, responses={200: PrivateListingSerializer}, tags=["Property Moderation"], summary="Take down a listing with a recorded reason")
    def post(self, request, pk):
        data = ArchiveReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        listing = services.archive_listing(actor=request.user, listing_id=pk, staff=True, **data.validated_data)
        return Response(self.serialize(listing))


class StaffPhotoView(StaffPropertyView):
    @extend_schema(responses={(200, "image/jpeg"): OpenApiTypes.BINARY}, tags=["Property Moderation"], summary="Inspect a private photo before publication")
    def get(self, request, pk, photo_id):
        return _image_response(get_object_or_404(PropertyPhoto, pk=photo_id, listing_id=pk))
