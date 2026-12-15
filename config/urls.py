# Shared urls infrastructure for the API.
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from common.views import health

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", health, name="health"),
    # Feature APIs (one include per app)
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/applications/", include("apps.accounts.application_urls")),
    path("api/v1/properties/", include("apps.properties.urls")),
    # API documentation for the frontend team
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    path("api/v1/waitlist/", include("apps.waitlist.urls")),
]
