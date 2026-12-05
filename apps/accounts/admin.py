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
from .models import KYCDocument, KYCSubmission, SecurityAuditEvent, User



class UserCreationForm(BaseUserCreationForm):
    class Meta:
        model = User
        fields = ("email", "first_name", "last_name", "phone_number", "role")


class UserChangeForm(DjangoUserChangeForm):
    class Meta(DjangoUserChangeForm.Meta):
        model = User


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
    readonly_fields = ("user_id", "last_login", "date_joined", "updated_at")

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

    def save_model(self, request, obj, form, change):
        previous = User.objects.filter(pk=obj.pk).first() if change else None
        super().save_model(request, obj, form, change)
        if previous is None:
            services.log_security_event(request.user, "administrative_account_created", obj, {"role": obj.role})
        else:
            if previous.role != obj.role:
                services.log_security_event(
                    request.user, "account_role_changed", obj, {"from": previous.role, "to": obj.role}
                )
            if previous.is_active != obj.is_active:
                services.log_security_event(
                    request.user, "account_activation_changed", obj, {"is_active": obj.is_active}
                )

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


class KYCDocumentInline(admin.TabularInline):
    model = KYCDocument
    extra = 0
    can_delete = False
    fields = ("document_type", "uploaded_at", "view_file")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="File")
    def view_file(self, obj):
        if not obj.pk:
            return "-"
        url = reverse("admin:accounts_kycdocument_file", args=[obj.pk])
        return format_html('<a href="{}" target="_blank">Open file</a>', url)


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

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if change and "status" in form.changed_data:
            obj.reviewed_by = request.user
            obj.reviewed_at = timezone.now()
        super().save_model(request, obj, form, change)

    def get_urls(self):
        custom = [
            path("document/<uuid:doc_id>/",
                 self.admin_site.admin_view(self.download_document),
                 name="accounts_kycdocument_file"),
        ]
        return custom + super().get_urls()

    def download_document(self, request, doc_id):
        if not self.has_view_permission(request):
            raise PermissionDenied
        doc = get_object_or_404(KYCDocument, pk=doc_id)
        return FileResponse(doc.document.open("rb"), filename=os.path.basename(doc.document.name))
