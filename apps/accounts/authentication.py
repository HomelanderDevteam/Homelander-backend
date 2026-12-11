# Bearer and HttpOnly cookie JWT authentication with session-version and CSRF checks.
from rest_framework.authentication import CSRFCheck
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

from .auth_cookies import ACCESS_COOKIE


# Run Django CSRF validation before trusting an unsafe browser request.
def enforce_csrf(request):
    check = CSRFCheck(lambda req: None)
    check.process_request(request)
    reason = check.process_view(request, lambda req: None, (), {})
    if reason:
        raise PermissionDenied(f"CSRF validation failed: {reason}")


# Check current database session version and email proof for every JWT request.
class CookieJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if validated_token.get("auth_version", 0) != user.auth_version:
            raise AuthenticationFailed("This session has expired. Please sign in again.")
        if not user.email_verified:
            raise AuthenticationFailed("Verify your email address before signing in.")
        return user

    def authenticate(self, request):
        header = self.get_header(request)
        if header is not None:
            return super().authenticate(request)

        raw_token = request.COOKIES.get(ACCESS_COOKIE)
        if raw_token is None:
            return None

        if request.method not in ("GET", "HEAD", "OPTIONS", "TRACE"):
            enforce_csrf(request)

        validated_token = self.get_validated_token(raw_token.encode())
        return self.get_user(validated_token), validated_token
