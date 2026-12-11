"""Django application reviews call the same scoped, audited services as the custom panel."""
from django.contrib import admin

from . import services
from .models import AgentApplication, OwnerApplication
from .permissions import can_review


class ApplicationAdmin(admin.ModelAdmin):
    """Application evidence is immutable; staff can only make the pending review decision."""
    list_display = ("id", "user", "status", "submitted_at", "reviewed_by")
    list_filter = ("status", "submitted_at")
    search_fields = ("user__email", "user__first_name", "user__last_name", "user__user_id")
    ordering = ("-submitted_at",)
    review_permission = None
    review_service = None

    def has_view_permission(self, request, obj=None):
        return can_review(request.user, self.review_permission)

    def has_module_permission(self, request):
        # Make the sidebar agree with the same role checks used on individual pages.
        return self.has_view_permission(request)

    def has_change_permission(self, request, obj=None):
        # Block self-review at the admin boundary as well as in the transactional service.
        return self.has_view_permission(request, obj) and (obj is None or obj.user_id != request.user.pk)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        editable = {"status", "rejection_reason"} if obj is not None and obj.status == "PENDING" else set()
        return tuple(field.name for field in self.model._meta.fields if field.name not in editable)

    def save_model(self, request, obj, form, change):
        if change and "status" in form.changed_data:
            # Never save the form's stale status over a concurrent reviewer decision.
            self.review_service(application_id=obj.pk, reviewer=request.user,
                                decision=obj.status, rejection_reason=obj.rejection_reason)


@admin.register(AgentApplication)
class AgentApplicationAdmin(ApplicationAdmin):
    review_permission = "agents.verify"
    review_service = staticmethod(services.review_agent_application)


@admin.register(OwnerApplication)
class OwnerApplicationAdmin(ApplicationAdmin):
    review_permission = "owners.review"
    review_service = staticmethod(services.review_owner_application)
