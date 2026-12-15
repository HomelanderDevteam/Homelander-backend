"""Static route prefixes precede UUID detail routes to keep public and private APIs distinct."""
from django.urls import path
from . import views

app_name = "properties"
urlpatterns = [
    path("", views.PublicListingListView.as_view(), name="browse"),
    path("my/", views.MyListingsView.as_view(), name="my-list"),
    path("my/<uuid:pk>/", views.MyListingDetailView.as_view(), name="my-detail"),
    path("my/<uuid:pk>/submit/", views.ListingSubmitView.as_view(), name="submit"),
    path("my/<uuid:pk>/reopen/", views.ListingReopenView.as_view(), name="reopen"),
    path("my/<uuid:pk>/agent/", views.ListingAgentView.as_view(), name="assign-agent"),
    path("my/<uuid:pk>/photos/", views.PhotoUploadView.as_view(), name="upload-photo"),
    path("my/<uuid:pk>/photos/<uuid:photo_id>/", views.PhotoDeleteView.as_view(), name="delete-photo"),
    path("my/<uuid:pk>/photos/<uuid:photo_id>/file/", views.PrivatePhotoView.as_view(), name="private-photo"),
    path("authorizations/", views.AuthorizationsView.as_view(), name="authorizations"),
    path("authorizations/<uuid:pk>/", views.AuthorizationRevokeView.as_view(), name="revoke-authorization"),
    path("staff/", views.StaffListingListView.as_view(), name="staff-list"),
    path("staff/<uuid:pk>/", views.StaffListingDetailView.as_view(), name="staff-detail"),
    path("staff/<uuid:pk>/review/", views.StaffReviewView.as_view(), name="review"),
    path("staff/<uuid:pk>/archive/", views.StaffArchiveView.as_view(), name="staff-archive"),
    path("staff/<uuid:pk>/photos/<uuid:photo_id>/file/", views.StaffPhotoView.as_view(), name="staff-photo"),
    path("media/<uuid:photo_id>/", views.PublicPhotoView.as_view(), name="public-photo"),
    path("<uuid:pk>/", views.PublicListingDetailView.as_view(), name="detail"),
]
