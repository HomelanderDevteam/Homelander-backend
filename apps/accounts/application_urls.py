from django.urls import path

from . import application_views as views

app_name = "applications"

urlpatterns = [
    path("agent/", views.AgentApplicationView.as_view(), name="agent"),
    path("owner/", views.OwnerApplicationView.as_view(), name="owner"),

    path(
        "admin/",
        views.ApplicationAdminListView.as_view(),
        name="admin-list",
    ),
    path(
        "admin/<str:application_type>/<uuid:application_id>/review/",
        views.ApplicationAdminReviewView.as_view(),
        name="admin-review",
    ),
]
