
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenRefreshView
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAdminUser

from . import selectors, services
from .models import (
    AgentApplication,
    OwnerApplication,
    KYCSubmission,
)
from .serializers import (
    AuthResponseSerializer,
    ChangePasswordSerializer,
    LoginSerializer,
    GoogleAuthSerializer,
    LogoutSerializer,
    ProfileUpdateSerializer,
    RegisterSerializer,
    TokenPairSerializer,
    UserSerializer,
    KYCSubmissionSerializer,
    KYCSubmitSerializer,
    KYCReviewSerializer,
    AgentApplicationSubmitSerializer,
    OwnerApplicationSubmitSerializer,
    AgentApplicationSerializer,
    OwnerApplicationSerializer,
)


TAG = ["Authentication"]
APPLICATION_TAG = ["Applications"]


class PublicAPIView(APIView):
    """Endpoints that do not need a login.

    authentication_classes is empty on purpose: if the app sends an old or expired token
    to login/register, the request must still work instead of failing with a token error.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]


class RegisterView(PublicAPIView):
    throttle_scope = "register"

    @extend_schema(request=RegisterSerializer, responses={201: AuthResponseSerializer}, tags=TAG,
                   summary="Create an account", description="Creates the account and logs the user in.")
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        user = services.register_user(
            first_name=data["first_name"],
            last_name=data["last_name"],
            email=data["email"],
            phone_number=data.get("phone_number"),
            password=data["password"],
        )

        tokens = services.issue_tokens_for_user(user)

        return Response(
            {
                "user": UserSerializer(user).data,
                **tokens,
            },
            status=status.HTTP_201_CREATED,
        )



class LoginView(PublicAPIView):
    throttle_scope = "login"

    @extend_schema(
        request=LoginSerializer,
        responses={200: AuthResponseSerializer},
        tags=TAG,
        summary="Log in with email and password",
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user, tokens = services.login_user(
            **serializer.validated_data
        )

        return Response(
            {
                "user": UserSerializer(user).data,
                **tokens,
            },
            status=status.HTTP_200_OK,
        )


class GoogleAuthView(PublicAPIView):
    throttle_scope = "google"

    @extend_schema(
        request=GoogleAuthSerializer,
        responses={200: AuthResponseSerializer},
        tags=TAG,
        summary="Sign up or log in with Google",
        description=(
            "Authenticates a Google account using its verified email. "
            "A phone number is optional."
        ),
    )
    def post(self, request):
        serializer = GoogleAuthSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        user, tokens = services.google_authenticate(
            token=data["id_token"],
            phone_number=data.get("phone_number"),
        )

        return Response(
            {
                "user": UserSerializer(user).data,
                **tokens,
            },
            status=status.HTTP_200_OK,
        )


class RefreshView(TokenRefreshView):
    """Exchange a refresh token for a new access token (and a new refresh token)."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "refresh"

    @extend_schema(tags=TAG, summary="Get a new access token",
                   description="The old refresh token stops working; store the new one that comes back.")
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


class LogoutView(PublicAPIView):
    """Needs only the refresh token, so users can still log out after their access token expired."""

    @extend_schema(request=LogoutSerializer, responses={200: OpenApiResponse(description="Logged out")}, tags=TAG,
                   summary="Log out (blacklists the refresh token)")
    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.logout_user(refresh_token=serializer.validated_data["refresh"])
        return Response({"detail": "Logged out."}, status=status.HTTP_200_OK)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: UserSerializer}, tags=TAG, summary="Get my profile")
    def get(self, request):
        return Response(UserSerializer(request.user).data)

    @extend_schema(request=ProfileUpdateSerializer, responses={200: UserSerializer}, tags=TAG,
                   summary="Update my profile", description="Only first name, last name and email can be changed.")
    def patch(self, request):
        serializer = ProfileUpdateSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = services.update_profile(user=request.user, **serializer.validated_data)
        return Response(UserSerializer(user).data)


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password"

    @extend_schema(request=ChangePasswordSerializer, responses={200: TokenPairSerializer}, tags=TAG,
                   summary="Change my password",
                   description="Signs the user out of every device and returns fresh tokens for this one.")
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        tokens = services.change_password(user=request.user, new_password=serializer.validated_data["new_password"])
        return Response(tokens, status=status.HTTP_200_OK)

class KYCView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(responses={200: KYCSubmissionSerializer}, tags=TAG,
                   summary="Get my latest KYC submission",
                   description="Returns status NOT_SUBMITTED if the user has never submitted.")
    def get(self, request):
        submission = selectors.get_latest_kyc(request.user)
        if submission is None:
            return Response({"status": "NOT_SUBMITTED"})
        return Response(KYCSubmissionSerializer(submission).data)

    @extend_schema(request={"multipart/form-data": KYCSubmitSerializer},
                   responses={201: KYCSubmissionSerializer}, tags=TAG,
                   summary="Submit KYC documents")
    def post(self, request):
        serializer = KYCSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        submission = services.submit_kyc(
            user=request.user, documents=list(zip(data["document_types"], data["documents"]))
        )
        return Response(KYCSubmissionSerializer(submission).data, status=status.HTTP_201_CREATED)

class AgentApplicationView(APIView):
    permission_classes = [IsAuthenticated]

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


class OwnerApplicationView(APIView):
    permission_classes = [IsAuthenticated]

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
class ApplicationAdminListView(APIView):
    permission_classes = [IsAdminUser]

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


class ApplicationAdminReviewView(APIView):
    permission_classes = [IsAdminUser]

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
class KYCAdminPendingListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        responses={200: KYCSubmissionSerializer(many=True)},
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

        serializer = KYCSubmissionSerializer(
            submissions,
            many=True,
        )

        return Response(serializer.data)

class KYCAdminReviewView(APIView):
        permission_classes = [IsAdminUser]

        @extend_schema(
            request=KYCReviewSerializer,
            responses={200: KYCSubmissionSerializer},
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
                KYCSubmissionSerializer(submission).data,
                status=status.HTTP_200_OK,
            )