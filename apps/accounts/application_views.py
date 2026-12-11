"""Owner/agent application and KYC review endpoints for the custom staff panel."""
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import NotFound
from django.http import FileResponse
from django.shortcuts import get_object_or_404

from . import services
from .models import AgentApplication, OwnerApplication, KYCSubmission, KYCDocument
from .permissions import HasVerifiedEmail, CanReviewKYC, CanReviewApplications, can_review
from .serializers import (
    AgentApplicationSerializer, AgentApplicationSubmitSerializer,
    OwnerApplicationSerializer, OwnerApplicationSubmitSerializer,
    KYCSubmissionSerializer, KYCReviewSerializer, KYCAdminSubmissionSerializer,
)

TAG = ["KYC Review"]
APPLICATION_TAG = ["Applications"]


class KYCAdminDocumentView(APIView):
    """A reviewer can inspect evidence without publishing private storage URLs."""
    permission_classes = [CanReviewKYC]

    @extend_schema(responses={(200, "application/octet-stream"): bytes}, tags=TAG,
                   summary="Download a private KYC document for review")
    def get(self, request, document_id):
        document = get_object_or_404(KYCDocument, pk=document_id)
        try:
            stream = document.document.open("rb")
        except FileNotFoundError:
            raise NotFound("Document file is unavailable.")
        # Attachment delivery avoids executing uploaded content in the dashboard origin.
        return FileResponse(stream, as_attachment=True, filename=document.document.name.rsplit("/", 1)[-1])

# List the authenticated user's own requests or submit a new eligible agent application.
class AgentApplicationView(APIView):
    permission_classes = [IsAuthenticated, HasVerifiedEmail]

    @extend_schema(
        responses={200: AgentApplicationSerializer(many=True)},
        tags=APPLICATION_TAG,
        summary="Get my agent applications",
    )
    def get(self, request):
        applications = AgentApplication.objects.filter(
            user=request.user
        ).order_by("-submitted_at")

        return Response(
            AgentApplicationSerializer(applications, many=True).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        request=AgentApplicationSubmitSerializer,
        responses={201: AgentApplicationSerializer},
        tags=APPLICATION_TAG,
        summary="Submit an agent application",
        description="Requires an approved KYC submission.",
    )
    def post(self, request):
        serializer = AgentApplicationSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        application = services.submit_agent_application(
            user=request.user,
            **serializer.validated_data,
        )

        return Response(
            AgentApplicationSerializer(application).data,
            status=status.HTTP_201_CREATED,
        )

# List the authenticated user's own requests or submit a new eligible owner application.
class OwnerApplicationView(APIView):
    permission_classes = [IsAuthenticated, HasVerifiedEmail]

    @extend_schema(
        responses={200: OwnerApplicationSerializer(many=True)},
        tags=APPLICATION_TAG,
        summary="Get my owner applications",
    )
    def get(self, request):
        applications = OwnerApplication.objects.filter(
            user=request.user
        ).order_by("-submitted_at")

        return Response(
            OwnerApplicationSerializer(applications, many=True).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        request=OwnerApplicationSubmitSerializer,
        responses={201: OwnerApplicationSerializer},
        tags=APPLICATION_TAG,
        summary="Submit an owner application",
        description="Requires an approved KYC submission.",
    )
    def post(self, request):
        serializer = OwnerApplicationSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        application = services.submit_owner_application(
            user=request.user,
            **serializer.validated_data,
        )

        return Response(
            OwnerApplicationSerializer(application).data,
            status=status.HTTP_201_CREATED,
        )

# Filter both status and application type, then enforce each reviewer's authorized scope.
class ApplicationAdminListView(APIView):
    permission_classes = [CanReviewApplications]

    @extend_schema(
        responses={
            200: OpenApiResponse(
                description="Application records, filtered by type and status when supplied."
            )
        },
        tags=APPLICATION_TAG,
        summary="List agent and owner applications",
        description=(
                "Staff can filter by application type and status. "
                "Supported types: agent, owner. "
                "Supported statuses: PENDING, APPROVED, REJECTED."
        ),
    )
    def get(self, request):
        application_type = request.query_params.get("type")
        application_status = request.query_params.get("status")

        if application_type and application_type not in ("agent", "owner"):
            return Response(
                {"detail": "Type must be agent or owner."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        valid_statuses = ["PENDING", "APPROVED", "REJECTED"]

        if application_status and application_status not in valid_statuses:
            return Response(
                {"detail": "Invalid application status."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        agent_applications = AgentApplication.objects.select_related(
            "user", "reviewed_by"
        )

        owner_applications = OwnerApplication.objects.select_related(
            "user", "reviewed_by"
        )

        # A reviewer with only one scope must never receive the other type's records.
        if not can_review(request.user, "agents.verify"):
            agent_applications = agent_applications.none()
        if not can_review(request.user, "owners.review"):
            owner_applications = owner_applications.none()

        if application_status:
            agent_applications = agent_applications.filter(
                status=application_status
            )
            owner_applications = owner_applications.filter(
                status=application_status
            )

        if application_type == "agent":
            return Response(
                AgentApplicationSerializer(
                    agent_applications, many=True
                ).data
            )

        if application_type == "owner":
            return Response(
                OwnerApplicationSerializer(
                    owner_applications, many=True
                ).data
            )

        return Response({
            "agent_applications": AgentApplicationSerializer(
                agent_applications, many=True
            ).data,
            "owner_applications": OwnerApplicationSerializer(
                owner_applications, many=True
            ).data,
        })

# Dispatch decisions to the transactional service for the requested application type.
class ApplicationAdminReviewView(APIView):
    permission_classes = [CanReviewApplications]

    @extend_schema(
        request=KYCReviewSerializer,
        responses={
            200: OpenApiResponse(
                description="The reviewed agent or owner application."
            )
        },
        tags=APPLICATION_TAG,
        summary="Review an agent or owner application",
        description=(
                "Approve or reject an application. "
                "A rejection reason is required when rejecting."
        ),
    )
    def post(self, request, application_type, application_id):
        serializer = KYCReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        if application_type == "agent":
            application = services.review_agent_application(
                application_id=application_id,
                reviewer=request.user,
                decision=data["decision"],
                rejection_reason=data.get("rejection_reason", ""),
            )
            response_serializer = AgentApplicationSerializer

        elif application_type == "owner":
            application = services.review_owner_application(
                application_id=application_id,
                reviewer=request.user,
                decision=data["decision"],
                rejection_reason=data.get("rejection_reason", ""),
            )
            response_serializer = OwnerApplicationSerializer

        else:
            return Response(
                {"detail": "Type must be agent or owner."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            response_serializer(application).data,
            status=status.HTTP_200_OK,
        )

# Let scoped officers inspect pending identities without exposing public storage URLs.
class KYCAdminPendingListView(APIView):
    permission_classes = [CanReviewKYC]

    @extend_schema(
        responses={200: KYCAdminSubmissionSerializer(many=True)},
        tags=TAG,
        summary="List pending KYC submissions",
    )
    def get(self, request):
        submissions = (
            KYCSubmission.objects
            .filter(status=KYCSubmission.Status.PENDING)
            .select_related("user")
            .prefetch_related("documents")
            .order_by("submitted_at")
        )

        serializer = KYCAdminSubmissionSerializer(
            submissions,
            many=True,
        )

        return Response(serializer.data)

# Use the audited KYC service; terminal decisions cannot be overwritten.
class KYCAdminReviewView(APIView):
    permission_classes = [CanReviewKYC]

    @extend_schema(
        request=KYCReviewSerializer,
        responses={200: KYCAdminSubmissionSerializer},
        tags=TAG,
        summary="Review a KYC submission",
    )
    def post(self, request, submission_id):
        serializer = KYCReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        submission = services.review_kyc(
            submission_id=submission_id,
            reviewer=request.user,
            decision=serializer.validated_data["decision"],
            rejection_reason=serializer.validated_data.get(
                "rejection_reason",
                "",
            ),
        )

        return Response(
            KYCAdminSubmissionSerializer(submission).data,
            status=status.HTTP_200_OK,
        )
