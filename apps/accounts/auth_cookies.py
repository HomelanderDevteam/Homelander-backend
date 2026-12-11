# Set and clear browser credentials with matching cookie paths and secure flags.
from django.conf import settings


ACCESS_COOKIE = "hl_access"
REFRESH_COOKIE = "hl_refresh"


# Hide browser tokens from JavaScript and scope refresh credentials to auth routes.
def set_auth_cookies(response, tokens):
    common = {
        "secure": settings.AUTH_COOKIE_SECURE,
        "samesite": settings.AUTH_COOKIE_SAMESITE,
    }
    response.set_cookie(
        ACCESS_COOKIE,
        tokens["access"],
        max_age=int(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"].total_seconds()),
        httponly=True,
        path="/",
        **common,
    )
    response.set_cookie(
        REFRESH_COOKIE,
        tokens["refresh"],
        max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
        httponly=True,
        path="/api/v1/auth/",
        **common,
    )


# Use the original cookie paths so logout actually removes both browser credentials.
def clear_auth_cookies(response):
    response.delete_cookie(
        ACCESS_COOKIE,
        path="/",
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )
    response.delete_cookie(
        REFRESH_COOKIE,
        path="/api/v1/auth/",
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )
