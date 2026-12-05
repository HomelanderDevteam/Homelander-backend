
from django.middleware.csrf import get_token
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenRefreshView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework.parsers import FormParser, MultiPartParser

from . import selectors, services
from .auth_cookies import REFRESH_COOKIE, clear_auth_cookies, set_auth_cookies
from .authentication import enforce_csrf
from .models import SecurityAuditEvent, User
from .permissions import IsAdminOrSuperAdmin, IsSuperAdmin
from .serializers import (
    AdminCreateSerializer,
    AdminUpdateSerializer,
    AuthResponseSerializer,
    ChangePasswordSerializer,
    CsrfTokenResponseSerializer,
    DetailResponseSerializer,
    EmailTokenSerializer,
    LoginSerializer,
    GoogleAuthSerializer,
    LogoutSerializer,
    PasswordResetRequestSerializer,
    PasswordResetSerializer,
    ProfileUpdateSerializer,
    RefreshRequestSerializer,
    RegisterSerializer,
    RegistrationResponseSerializer,
    SessionResponseSerializer,
    SecurityAuditEventSerializer,
    UserActivationSerializer,
    UserRoleUpdateSerializer,
    UserSerializer,
    KYCSubmissionSerializer,
    KYCSubmitSerializer,
)


TAG = ["Authentication"]


class PublicAPIView(APIView):
    """Endpoints that do not need a login.

    authentication_classes is empty on purpose: if the app sends an old or expired token
    to login/register, the request must still work instead of failing with a token error.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]

    def initial(self, request, *args, **kwargs):
        if request.method not in ("GET", "HEAD", "OPTIONS", "TRACE") and request.headers.get("Origin"):
            enforce_csrf(request)
        super().initial(request, *args, **kwargs)


class CsrfView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(responses={200: CsrfTokenResponseSerializer}, tags=TAG, summary="Get a CSRF token")
    def get(self, request):
        return Response({"csrfToken": get_token(request)})


def _auth_response(request, user, tokens, response_status=status.HTTP_200_OK):
    if request.headers.get("Origin"):
        response = Response({"user": UserSerializer(user).data}, status=response_status)
        set_auth_cookies(response, tokens)
        return response
    return Response(
        {"user": UserSerializer(user).data, **tokens},
        status=response_status,
    )

class RegisterView(PublicAPIView):
    throttle_scope = "register"

    @extend_schema(request=RegisterSerializer, responses={201: RegistrationResponseSerializer}, tags=TAG,
                   summary="Create a user account", description="Creates a user account and sends an email verification link.")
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
        services.send_verification_email(user)
        return Response(
            {
                "detail": "Account created. Check your email to verify it before signing in.",
                "user": UserSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )



class LoginView(PublicAPIView):
    throttle_scope = "login"
    expected_role = None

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
            **serializer.validated_data,
            expected_role=self.expected_role,
        )

        return _auth_response(request, user, tokens)


class AdminLoginView(LoginView):
    expected_role = User.Role.ADMIN


class SuperAdminLoginView(LoginView):
    expected_role = User.Role.SUPER_ADMIN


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

        return _auth_response(request, user, tokens)


class RefreshView(TokenRefreshView):
    """Exchange a refresh token for a new access token (and a new refresh token)."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "refresh"

    @extend_schema(
        request=RefreshRequestSerializer,
        responses={200: SessionResponseSerializer},
        tags=TAG,
        summary="Refresh the current session",
        description="Browser clients refresh through the HttpOnly cookie; native clients use the refresh token body.",
    )
    def post(self, request, *args, **kwargs):
        if request.headers.get("Origin"):
            enforce_csrf(request)
        data = request.data.copy()
        cookie_refresh = request.COOKIES.get(REFRESH_COOKIE)
        if cookie_refresh:
            data["refresh"] = cookie_refresh
        if not data.get("refresh"):
            return Response({"detail": "Refresh token required."}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            refresh_token = RefreshToken(data["refresh"])
            user = User.objects.filter(pk=refresh_token[api_settings.USER_ID_CLAIM]).first()
        except (TokenError, KeyError, ValueError, TypeError):
            user = None
        if (
            user is None
            or not user.is_active
            or not user.email_verified
            or refresh_token.get("auth_version", 0) != user.auth_version
        ):
            return Response({"detail": "Refresh token is no longer valid."}, status=status.HTTP_401_UNAUTHORIZED)
        request._full_data = data
        response = super().post(request, *args, **kwargs)
        if response.status_code != status.HTTP_200_OK:
            return response
        if request.headers.get("Origin"):
            tokens = response.data
            result = Response({"detail": "Session refreshed."})
            set_auth_cookies(result, tokens)
            return result
        return response


class LogoutView(PublicAPIView):
    """Needs only the refresh token, so users can still log out after their access token expired."""

    @extend_schema(request=LogoutSerializer, responses={200: DetailResponseSerializer}, tags=TAG,
                   summary="Log out (blacklists the refresh token)")
    def post(self, request):
        data = request.data.copy()
        if not data.get("refresh") and request.COOKIES.get(REFRESH_COOKIE):
            data["refresh"] = request.COOKIES[REFRESH_COOKIE]
        serializer = LogoutSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        services.logout_user(refresh_token=serializer.validated_data["refresh"])
        response = Response({"detail": "Logged out."}, status=status.HTTP_200_OK)
        clear_auth_cookies(response)
        return response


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
        response = Response(UserSerializer(user).data)
        if not user.email_verified:
            response.data["detail"] = "Email updated. Verify the new address before signing in again."
            clear_auth_cookies(response)
        return response


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password"

    @extend_schema(request=ChangePasswordSerializer, responses={200: SessionResponseSerializer}, tags=TAG,
                   summary="Change my password",
                   description="Signs the user out of every device and returns fresh tokens for this one.")
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        tokens = services.change_password(user=request.user, new_password=serializer.validated_data["new_password"])
        if request.headers.get("Origin"):
            response = Response({"detail": "Password changed."}, status=status.HTTP_200_OK)
            set_auth_cookies(response, tokens)
            return response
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


class EmailVerificationView(PublicAPIView):
    @extend_schema(request=EmailTokenSerializer, responses={200: AuthResponseSerializer}, tags=TAG)
    def post(self, request):
        serializer = EmailTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.verify_user_email(**serializer.validated_data)
        return _auth_response(request, user, services.issue_tokens_for_user(user))


class PasswordResetRequestView(PublicAPIView):
    throttle_scope = "register"

    @extend_schema(
        request=PasswordResetRequestSerializer,
        responses={200: DetailResponseSerializer},
        tags=TAG,
        summary="Request a password reset email",
    )
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.request_password_reset(email=serializer.validated_data["email"])
        return Response({"detail": "If that account exists, password reset instructions have been sent."})


class PasswordResetView(PublicAPIView):
    throttle_scope = "register"

    @extend_schema(
        request=PasswordResetSerializer,
        responses={200: DetailResponseSerializer},
        tags=TAG,
        summary="Reset a password",
    )
    def post(self, request):
        serializer = PasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.reset_user_password(
            uid=serializer.validated_data["uid"],
            token=serializer.validated_data["token"],
            password=serializer.validated_data["password"],
        )
        return Response({"detail": "Password reset successfully."})


class AdminListCreateView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses={200: UserSerializer(many=True)}, tags=TAG, summary="List admin accounts")
    def get(self, request):
        users = User.objects.filter(role=User.Role.ADMIN).order_by("user_id")
        return Response(UserSerializer(users, many=True).data)

    @extend_schema(
        request=AdminCreateSerializer,
        responses={201: UserSerializer},
        tags=TAG,
        summary="Create an admin account",
    )
    def post(self, request):
        serializer = AdminCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.create_administrative_user(
            actor=request.user,
            role=User.Role.ADMIN,
            **serializer.validated_data,
        )
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class AdminDetailView(APIView):
    permission_classes = [IsSuperAdmin]

    def get_object(self, pk):
        try:
            return User.objects.get(pk=pk, role=User.Role.ADMIN)
        except User.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound("Admin account not found.")

    @extend_schema(
        request=AdminUpdateSerializer,
        responses={200: UserSerializer},
        tags=TAG,
        summary="Update an admin account",
    )
    def patch(self, request, pk):
        user = self.get_object(pk)
        serializer = AdminUpdateSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = services.update_administrative_user(
            actor=request.user,
            user=user,
            fields=serializer.validated_data,
        )
        return Response(UserSerializer(user).data)

    @extend_schema(
        responses={204: OpenApiResponse(description="Admin account deactivated")},
        tags=TAG,
        summary="Deactivate an admin account",
    )
    def delete(self, request, pk):
        user = self.get_object(pk)
        services.deactivate_administrative_user(actor=request.user, user=user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserListView(APIView):
    permission_classes = [IsAdminOrSuperAdmin]

    @extend_schema(responses={200: UserSerializer(many=True)}, tags=TAG, summary="List user accounts")
    def get(self, request):
        users = User.objects.filter(role=User.Role.USER).order_by("user_id")
        return Response(UserSerializer(users[:100], many=True).data)


class UserDetailView(APIView):
    permission_classes = [IsAdminOrSuperAdmin]

    @extend_schema(
        request=UserActivationSerializer,
        responses={200: UserSerializer},
        tags=TAG,
        summary="Activate or deactivate a user account",
    )
    def patch(self, request, pk):
        try:
            user = User.objects.get(pk=pk, role=User.Role.USER)
        except User.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound("User account not found.")
        serializer = UserActivationSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user.is_active = serializer.validated_data["is_active"]
        user.save(update_fields=["is_active", "updated_at"])
        if not user.is_active:
            services.revoke_all_tokens(user)
        services.log_security_event(
            request.user, "account_activation_changed", user, {"is_active": user.is_active}
        )
        return Response(UserSerializer(user).data)


class UserRoleView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(
        request=UserRoleUpdateSerializer,
        responses={200: UserSerializer},
        tags=TAG,
        summary="Promote a user to Admin or Super Admin",
    )
    def patch(self, request, pk):
        try:
            user = User.objects.get(pk=pk, role=User.Role.USER)
        except User.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound("Normal user account not found.")

        serializer = UserRoleUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.promote_user_role(
            actor=request.user,
            user=user,
            role=serializer.validated_data["role"],
        )
        return Response(UserSerializer(user).data)


class SuperAdminCreateView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(
        responses={200: UserSerializer(many=True)},
        tags=TAG,
        summary="List Super Admin accounts",
    )
    def get(self, request):
        users = User.objects.filter(role=User.Role.SUPER_ADMIN).order_by("user_id")
        return Response(UserSerializer(users, many=True).data)

    @extend_schema(
        request=AdminCreateSerializer,
        responses={201: UserSerializer},
        tags=TAG,
        summary="Create a Super Admin account",
    )
    def post(self, request):
        serializer = AdminCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.create_administrative_user(
            actor=request.user,
            role=User.Role.SUPER_ADMIN,
            **serializer.validated_data,
        )
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class SecurityAuditListView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(
        responses={200: SecurityAuditEventSerializer(many=True)},
        tags=TAG,
        summary="List security audit events",
    )
    def get(self, request):
        events = SecurityAuditEvent.objects.select_related("actor").all()[:100]
        return Response(SecurityAuditEventSerializer(events, many=True).data)
