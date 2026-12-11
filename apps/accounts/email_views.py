"""Email actions use POST so mail scanners cannot consume links by fetching them."""
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import email_services
from .views import PublicAPIView


class EmailRequestSerializer(serializers.Serializer):
    # Syntax validation is public; membership in the user database is never returned.
    email = serializers.EmailField(max_length=255)


class EmailLinkTokenSerializer(serializers.Serializer):
    # Both values come from the emailed frontend link query parameters.
    uid = serializers.CharField(max_length=100)
    token = serializers.CharField(max_length=200)


class PasswordResetConfirmSerializer(EmailLinkTokenSerializer):
    # Keep new password values out of serialized responses and generated examples.
    new_password = serializers.CharField(write_only=True)
    new_password_confirm = serializers.CharField(write_only=True)


class VerificationSendView(APIView):
    """Only send verification to the authenticated user's stored address."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "email_verification"

    @extend_schema(request=None, responses={200: OpenApiResponse(description="Verification requested")}, tags=["Authentication"])
    def post(self, request):
        email_services.send_verification_email(request.user)
        return Response({"detail": "If verification is needed, an email has been requested."})


class VerificationResendView(PublicAPIView):
    """An unverified user cannot log in yet, so allow a generic email-based resend."""
    throttle_scope = "email_verification"

    @extend_schema(request=EmailRequestSerializer, responses={200: OpenApiResponse(description="Verification requested")}, tags=["Authentication"])
    def post(self, request):
        serializer = EmailRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        from .models import User
        user = User.objects.filter(email=serializer.validated_data["email"].strip().lower()).first()
        if user:
            email_services.send_verification_email(user)
        return Response({"detail": "If verification is needed, an email has been requested."})


class VerificationConfirmView(PublicAPIView):
    throttle_scope = "email_confirm"

    @extend_schema(request=EmailLinkTokenSerializer, responses={200: OpenApiResponse(description="Email verified")}, tags=["Authentication"])
    def post(self, request):
        # The signed link is the credential, so an expired bearer token is irrelevant.
        serializer = EmailLinkTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email_services.verify_email(**serializer.validated_data)
        return Response({"detail": "Email verified."})


class PasswordResetRequestView(PublicAPIView):
    throttle_scope = "password_reset"

    @extend_schema(request=EmailRequestSerializer, responses={200: OpenApiResponse(description="Reset requested")}, tags=["Authentication"])
    def post(self, request):
        serializer = EmailRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email_services.request_password_reset(serializer.validated_data["email"])
        return Response({"detail": "If the account is eligible, a password reset email has been requested."})


class PasswordResetConfirmView(PublicAPIView):
    throttle_scope = "email_confirm"

    @extend_schema(request=PasswordResetConfirmSerializer, responses={200: OpenApiResponse(description="Password reset")}, tags=["Authentication"])
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email_services.reset_password(**serializer.validated_data)
        return Response({"detail": "Password reset. Please log in with your new password."})
