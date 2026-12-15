"""
Settings shared by every environment.
Environment-specific values come from environment variables (.env file locally).
"""
import os
from datetime import timedelta
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
# Existing host environment variables take precedence over values in the local file.
load_dotenv(BASE_DIR / ".env")

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")

# Development prints messages to the console; production should configure SMTP.
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "true").lower() == "true"
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "false").lower() == "true"
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "HomeLander <noreply@localhost>")
# Trusted frontend pages receive uid/token query parameters and submit confirmation forms.
EMAIL_VERIFICATION_URL = os.environ.get("EMAIL_VERIFICATION_URL", "http://localhost:3000/verify-email")
PASSWORD_RESET_URL = os.environ.get("PASSWORD_RESET_URL", "http://localhost:3000/reset-password")
PASSWORD_RESET_TIMEOUT = int(os.environ.get("EMAIL_TOKEN_TIMEOUT_SECONDS", "3600"))


# Parse common environment spellings such as true, yes, and 1.
def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


# Split comma-separated environment values and discard empty entries.
def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


SECRET_KEY = os.environ.get("SECRET_KEY", "")
DEBUG = env_bool("DEBUG", False)
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
# Production can point this at a persistent private volume.
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", BASE_DIR / "private_media"))

# ---------------------------------------------------------------------------
# Applications. Each HomeLander feature is its own app inside apps/ (modular monolith).
# ---------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]
THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "drf_spectacular",
]
LOCAL_APPS = [
    "apps.accounts",
    "apps.waitlist",
    "apps.properties",
    # Next features go here, one app each:
    # "apps.kyc", "apps.verification",
    # "apps.chat", "apps.payments", "apps.commissions", "apps.audit",
]
INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS 

AUTH_USER_MODEL = "accounts.User"
# Django admin uses session authentication through this email-aware backend.
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.IdentifierBackend"]

# Order matters: sessions must exist before authentication and message handling.
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# SQLite by default so the project runs with zero setup; set DATABASE_URL for PostgreSQL.
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Serializers invoke these validators explicitly before registration or password changes.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
# Store timezone-aware timestamps; Lagos is the project's default display timezone.
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
# collectstatic writes here; private identity documents belong under MEDIA_ROOT instead.
STATIC_ROOT = BASE_DIR / "staticfiles"

# Phone numbers without a country code are treated as Nigerian numbers.
DEFAULT_PHONE_COUNTRY_CODE = os.environ.get("DEFAULT_PHONE_COUNTRY_CODE", "234")

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.CookieJWTAuthentication"],
    # Secure by default: every endpoint needs login unless it says AllowAny.
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_THROTTLE_RATES": {
        "property_upload": "30/hour",
        "email_verification": "5/hour",
        "password_reset": "5/hour",
        "email_confirm": "20/hour",
        # Views opt into these scopes; defining a rate alone does not enable throttling.
        "login": os.environ.get("THROTTLE_LOGIN", "20/min"),
        "register": os.environ.get("THROTTLE_REGISTER", "30/hour"),
        "google": os.environ.get("THROTTLE_GOOGLE", "20/min"),
        "refresh": os.environ.get("THROTTLE_REFRESH", "60/min"),
        "password": os.environ.get("THROTTLE_PASSWORD", "10/hour"),

    },
}

SIMPLE_JWT = {
    # Bind tokens to the password hash so password changes revoke old access tokens.
    "CHECK_REVOKE_TOKEN": True,
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(os.environ.get("ACCESS_TOKEN_MINUTES", "30"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(os.environ.get("REFRESH_TOKEN_DAYS", "7"))),
    "ROTATE_REFRESH_TOKENS": True,
    # Clients must retain the replacement refresh token after each successful refresh.
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,  # we update it ourselves on login only
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# Generate the schema consumed by Swagger and ReDoc from endpoint annotations.
SPECTACULAR_SETTINGS = {
    # Role creation accepts a subset; give it a distinct schema enum name.
    "ENUM_NAME_OVERRIDES": {
        "IdentityStatusEnum": [("PENDING", "Pending"), ("APPROVED", "Approved"), ("REJECTED", "Rejected")],
        "ListingStatusEnum": [("DRAFT", "Draft"), ("PENDING", "Pending review"), ("PUBLISHED", "Published"), ("REJECTED", "Rejected"), ("ARCHIVED", "Archived")],
        "ApprovalDecisionEnum": [("APPROVED", "APPROVED"), ("REJECTED", "REJECTED")],
        "PropertyReviewDecisionEnum": [("PUBLISHED", "Published"), ("REJECTED", "Rejected"), ("ARCHIVED", "Archived")],
        "AccountRoleCategoryEnum": [("MARKETPLACE", "Marketplace"), ("OPERATIONAL", "Operational"), ("CUSTOM", "Custom")],
        "CreatableRoleCategoryEnum": [("CUSTOM", "Custom"), ("OPERATIONAL", "Operational")],
    },
    "TITLE": "HomeLander API",
    "DESCRIPTION": (
        "Complete HomeLander backend: email/Google authentication, verification and password recovery, "
        "profiles and sessions, account administration, scoped RBAC, private KYC, owner/agent applications, "
        "property listings and delegated agents, staff moderation, audit history, and waitlist.\n\n"
        "**Start:** register → verify email → log in → complete KYC → obtain owner/agent approval. "
        "Property drafts require staff approval before publication.\n\n"
        "**Postman/native:** omit Origin, clear browser auth cookies, obtain tokens from login, and "
        "use Authorize → bearerAuth with the access token (no Bearer prefix).\n\n"
        "**Browser/Swagger:** same-origin login may create HttpOnly cookies instead of returning token JSON. "
        "GET /api/v1/auth/csrf/ first; unsafe browser/cookie requests require X-CSRFToken. "
        "This hosted Swagger UI includes Django's same-origin CSRF handling.\n\n"
        "Examples contain dummy data. Replace UUIDs and email-link tokens. Login/session changes can "
        "revoke old tokens. Local development prints emails in the server terminal; production needs SMTP."
    ),
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # Documentation stays readable even if a browser retains an expired login cookie.
    "SERVE_AUTHENTICATION": [],
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
        "common.openapi.enrich_schema",
    ],
    "SWAGGER_UI_SETTINGS": {
        "deepLinking": True,
        "persistAuthorization": False,
        "displayRequestDuration": True,
        "filter": True,
        "docExpansion": "none",
    },
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": r"/api/v1",
}

# ---------------------------------------------------------------------------
# CORS (needed when a web frontend, e.g. Flutter web or the admin dashboard, calls the API)
# ---------------------------------------------------------------------------
CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", False)
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS")

# Write structured text to stdout/stderr so hosting platforms can collect application logs.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "{levelname} {asctime} {name} {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
}

# Browser sessions use HttpOnly JWT cookies; native clients may continue using Bearer tokens.
FRONTEND_BASE_URL = os.environ.get("FRONTEND_BASE_URL", "http://localhost:5173")
AUTH_COOKIE_SECURE = env_bool("AUTH_COOKIE_SECURE", not DEBUG)
AUTH_COOKIE_SAMESITE = os.environ.get("AUTH_COOKIE_SAMESITE", "Lax")
CSRF_COOKIE_SECURE = AUTH_COOKIE_SECURE
CSRF_COOKIE_SAMESITE = AUTH_COOKIE_SAMESITE
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")
