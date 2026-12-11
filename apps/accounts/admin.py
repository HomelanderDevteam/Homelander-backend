import os

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import BaseUserCreationForm
from django.contrib.auth.forms import UserChangeForm as DjangoUserChangeForm
from django.core.exceptions import PermissionDenied
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from . import services
from .permissions import can_review
from .models import KYCDocument, KYCSubmission, SecurityAuditEvent, User



# Use Django password confirmation and hashing when staff create accounts.
class UserCreationForm(BaseUserCreationForm):
    # Configure UserCreationForm fields, database options, or serializer exposure.
    class Meta:
        model = User
        fields = ("email", "first_name", "last_name", "phone_number", "role")


# Use the custom account model in the Django change form.
class UserChangeForm(DjangoUserChangeForm):
    # Configure UserChangeForm fields, database options, or serializer exposure.
    class Meta(DjangoUserChangeForm.Meta):
        model = User


# Configure account fields, searches, and staff bulk actions.
@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    ordering = ("-date_joined",)

    list_display = (
        "user_id",
        "email",
        "full_name",
        "role",
        "phone_number",
        "email_verified",
        "is_active",
        "is_staff",
        "date_joined",
    )

    list_filter = ("role", "email_verified", "is_active", "date_joined")
    search_fields = ("email", "first_name", "last_name", "phone_number")
    # Proof comes from verification links or the trusted account-creation workflow.
    readonly_fields = ("user_id", "last_login", "date_joined", "updated_at", "email_verified", "is_staff", "is_superuser")

    fieldsets = (
        (None, {"fields": ("user_id", "email", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name", "phone_number")}),
        (
            "Account access",
            {
                "fields": (
                    "is_active",
                    "email_verified",
                    "role",
                )
            },
        ),
        ("Django permissions", {"fields": ("is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Important dates", {"fields": ("last_login", "date_joined", "updated_at")}),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "first_name",
                    "last_name",
                    "phone_number",
                    "role",
                    "password1",
                    "password2",
                ),
            },
        ),
    )

    actions = ["activate_users", "deactivate_users"]

    def get_readonly_fields(self, request, obj=None):
        # A delegated Django staff user must not promote themselves through the role field.
        fields = super().get_readonly_fields(request, obj)
        if request.user.role != User.Role.SUPER_ADMIN:
            return (*fields, "role")
        return fields

    def has_add_permission(self, request):
        return request.user.role == User.Role.SUPER_ADMIN and super().has_add_permission(request)

    def save_model(self, request, obj, form, change):
        previous = User.objects.filter(pk=obj.pk).first() if change else None
        super().save_model(request, obj, form, change)
        if previous is None:
            services.log_security_event(request.user, "administrative_account_created", obj, {"role": obj.role})
        else:
            # Django's staff interface must revoke sessions just like the custom panel API.
            if previous.role != obj.role or previous.email != obj.email or previous.is_active != obj.is_active:
                services.revoke_all_tokens(obj)
            if previous.email != obj.email:
                services.send_verification_email(obj)
            if previous.role != obj.role:
                services.log_security_event(
                    request.user, "account_role_changed", obj, {"from": previous.role, "to": obj.role}
                )
            if previous.is_active != obj.is_active:
                services.log_security_event(
                    request.user, "account_activation_changed", obj, {"is_active": obj.is_active}
                )

    # Restore account access for selected records in one database update.
    @admin.action(description="Activate selected users")
    def activate_users(self, request, queryset):
        updated = 0
        for user in queryset:
            if not user.is_active:
                user.is_active = True
                user.save(update_fields=["is_active", "updated_at"])
                services.log_security_event(
                    request.user, "account_activation_changed", user, {"is_active": True}
                )
                updated += 1
        self.message_user(request, f"{updated} user(s) activated.")

    # Disable selected accounts while excluding the administrator making the request.
    @admin.action(description="Deactivate selected users")
    def deactivate_users(self, request, queryset):
        updated = 0
        for user in queryset.exclude(pk=request.user.pk):
            if user.is_active:
                user.is_active = False
                user.save(update_fields=["is_active", "updated_at"])
                services.revoke_all_tokens(user)
                services.log_security_event(
                    request.user, "account_activation_changed", user, {"is_active": False}
                )
                updated += 1
        self.message_user(request, f"{updated} user(s) deactivated.")


@admin.register(SecurityAuditEvent)
class SecurityAuditEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "action", "target_user_id")
    list_filter = ("action", "created_at")
    search_fields = ("action", "target_user_id", "actor__user_id")
    readonly_fields = ("actor", "action", "target_user_id", "details", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# Display document metadata and protected download links without allowing edits.
class KYCDocumentInline(admin.TabularInline):
    model = KYCDocument
    extra = 0
    can_delete = False
    fields = ("document_type", "uploaded_at", "view_file")
    readonly_fields = fields

    def has_view_permission(self, request, obj=None):
        # A scoped officer can inspect evidence without a separate Django model permission.
        return can_review(request.user, "verification.review")

    def has_change_permission(self, request, obj=None):
        return False

    # Disable manual creation here; records must originate from the submission workflow.
    def has_add_permission(self, request, obj=None):
        return False

    # Build a staff-only download route instead of publishing a media URL.
    @admin.display(description="File")
    def view_file(self, obj):
        if not obj.pk:
            return "-"
        url = reverse("admin:accounts_kycdocument_file", args=[obj.pk])
        return format_html('<a href="{}" target="_blank">Open file</a>', url)


# Review submissions and record the staff member responsible for a decision.
@admin.register(KYCSubmission)
class KYCSubmissionAdmin(admin.ModelAdmin):
    list_display = ("submission_reference", "user", "status", "submitted_at", "reviewed_by")
    list_filter = ("status", "submitted_at")
    search_fields = ("submission_reference", "user__phone_number", "user__email",
                     "user__first_name", "user__last_name")
    ordering = ("-submitted_at",)
    fields = ("submission_reference", "user", "submitted_at", "status",
              "rejection_reason", "reviewed_by", "reviewed_at")
    readonly_fields = ("submission_reference", "user", "submitted_at", "reviewed_by", "reviewed_at")
    inlines = [KYCDocumentInline]

    def has_view_permission(self, request, obj=None):
        return can_review(request.user, "verification.review")

    def has_module_permission(self, request):
        return self.has_view_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_view_permission(request, obj) and (obj is None or obj.user_id != request.user.pk)

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and obj.status != "PENDING":
            return (*self.readonly_fields, "status", "rejection_reason")
        return self.readonly_fields

    # Disable manual creation here; records must originate from the submission workflow.
    def has_add_permission(self, request):
        return False

    # Keep submission records available for review history.
    def has_delete_permission(self, request, obj=None):
        return False

    # Record reviewer identity and time when staff change the review status.
    def save_model(self, request, obj, form, change):
        if change and "status" in form.changed_data:
            # Use one decision path so Django admin cannot bypass scope checks or audit history.
            services.review_kyc(submission_id=obj.pk, reviewer=request.user,
                                decision=obj.status, rejection_reason=obj.rejection_reason)

    # Register the custom download route behind the admin site access check.
    def get_urls(self):
        custom = [
            path("document/<uuid:doc_id>/",
                 self.admin_site.admin_view(self.download_document),
                 name="accounts_kycdocument_file"),
        ]
        return custom + super().get_urls()

    # Require submission view permission before streaming a private file.
    def download_document(self, request, doc_id):
        if not self.has_view_permission(request):
            raise PermissionDenied
        doc = get_object_or_404(KYCDocument, pk=doc_id)
        return FileResponse(doc.document.open("rb"), filename=os.path.basename(doc.document.name))


# Register the new application models after their shared service dependencies are available.
from . import application_admin  # noqa: E402,F401
