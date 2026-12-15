# Shared views infrastructure for the API.
from django.db import connection
from django.http import JsonResponse
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny


# Check database connectivity and return a non-success status when it is unavailable.
@extend_schema(
    tags=["Health"], summary="Check API and database connectivity",
    responses={200: inline_serializer(name="HealthResponse", fields={
        "status": serializers.CharField(), "database": serializers.CharField(),
    }), 503: inline_serializer(name="DegradedHealthResponse", fields={
        "status": serializers.CharField(), "database": serializers.CharField(),
    })},
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    """Used by the hosting platform (and you) to check the service is alive."""
    try:
        connection.ensure_connection()
        database = "ok"
    except Exception:
        database = "unavailable"
    status = 200 if database == "ok" else 503
    return JsonResponse({"status": "ok" if status == 200 else "degraded", "database": database}, status=status)
