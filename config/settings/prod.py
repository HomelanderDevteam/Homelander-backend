# Shared prod infrastructure for the API.
import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import (
    AUTH_COOKIE_SAMESITE,
    AUTH_COOKIE_SECURE,
    CORS_ALLOW_ALL_ORIGINS,
    CORS_ALLOWED_ORIGINS,
    CSRF_TRUSTED_ORIGINS,
    FRONTEND_BASE_URL,
    MIDDLEWARE,
    ALLOWED_HOSTS,
    SECRET_KEY,
    env_bool,
    env_list,
)

if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY environment variable is required in production.")
if not os.environ.get("EMAIL_HOST"):
    raise ImproperlyConfigured("EMAIL_HOST must be configured for verification and password reset emails.")
if not FRONTEND_BASE_URL or "localhost" in FRONTEND_BASE_URL:
    raise ImproperlyConfigured("FRONTEND_BASE_URL must point to the deployed frontend.")
if not CORS_ALLOWED_ORIGINS or not CSRF_TRUSTED_ORIGINS:
    raise ImproperlyConfigured("Explicit CORS_ALLOWED_ORIGINS and CSRF_TRUSTED_ORIGINS are required.")
if CORS_ALLOW_ALL_ORIGINS:
    raise ImproperlyConfigured("CORS_ALLOW_ALL_ORIGINS must be false in production.")
if AUTH_COOKIE_SAMESITE.lower() == "none" and not AUTH_COOKIE_SECURE:
    raise ImproperlyConfigured("AUTH_COOKIE_SECURE must be true when SameSite=None is used.")

DEBUG = False

# Serve static files (admin CSS, API docs) from the app itself.
MIDDLEWARE = list(MIDDLEWARE)  # noqa: F405
MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

# Render (and similar hosts) tell us the public hostname through an environment variable.
render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME")

if render_host:
    ALLOWED_HOSTS = list(ALLOWED_HOSTS) + [render_host]

CSRF_TRUSTED_ORIGINS = list(CSRF_TRUSTED_ORIGINS) + env_list(
    "CSRF_TRUSTED_ORIGINS"
)

if render_host:
    CSRF_TRUSTED_ORIGINS.append(f"https://{render_host}")

CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(CSRF_TRUSTED_ORIGINS))

# Behind a proxy that terminates HTTPS.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", False)
SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]
SESSION_COOKIE_SECURE = AUTH_COOKIE_SECURE
CSRF_COOKIE_SECURE = AUTH_COOKIE_SECURE
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0"))

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
