"""Listing data is inspectable in Django admin; writes must use the audited workflow APIs."""
from django.contrib import admin
from .models import AgentAuthorization, PropertyListing, PropertyReview, PropertyPhoto
from .permissions import staff_can


class ReadOnlyPropertyAdmin(admin.ModelAdmin):
    def has_module_permission(self, request):
        return staff_can(request.user, "view")

    def has_view_permission(self, request, obj=None):
        return staff_can(request.user, "view")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PropertyListing)
class PropertyListingAdmin(ReadOnlyPropertyAdmin):
    list_display = ["title", "owner", "listing_type", "price", "currency", "status", "created_at"]
    list_filter = ["status", "listing_type", "property_type", "currency"]
    search_fields = ["title", "city", "owner__email"]


admin.site.register(AgentAuthorization, ReadOnlyPropertyAdmin)
admin.site.register(PropertyReview, ReadOnlyPropertyAdmin)
# FileField's default widget links to private storage; inspect photos through protected API routes.
@admin.register(PropertyPhoto)
class PropertyPhotoAdmin(ReadOnlyPropertyAdmin):
    exclude = ["image"]
