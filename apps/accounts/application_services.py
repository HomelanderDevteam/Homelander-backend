"""Application decisions, authorization, and marketplace grants share transaction boundaries."""
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from .exceptions import (
    ApplicationAlreadyActive, ApplicationAlreadyReviewed, ApplicationNotFound,
    KYCAlreadyReviewed, KYCSubmissionNotFound, KYCApprovalRequired,
)
from .models import AgentApplication, OwnerApplication, KYCSubmission, CustomAccountRole, RoleAssignmentHistory, User
from .permissions import can_review


def _require_reviewer(reviewer, permission):
    """Service callers must satisfy the same scoped permission as HTTP callers."""
    current = User.objects.filter(pk=reviewer.pk).first()
    if current is None:
        raise PermissionDenied("Reviewer account is unavailable.")
    if not can_review(current, permission):
        raise PermissionDenied("You do not have permission to review these records.")


def _decision(decision, rejection_reason):
    """Only pending records may become approved or rejected; rejections explain why."""
    if decision not in ("APPROVED", "REJECTED"):
        raise ValidationError({"decision": "Decision must be APPROVED or REJECTED."})
    reason = (rejection_reason or "").strip()
    if decision == "REJECTED" and not reason:
        raise ValidationError({"rejection_reason": "A reason is required when rejecting."})
    return reason if decision == "REJECTED" else ""


def _eligible_applicant(user):
    """Agent/owner marketplace roles never turn applicants into staff accounts."""
    if not user.is_active or not user.email_verified or user.role != User.Role.USER:
        raise PermissionDenied("An active, email-verified User account is required to apply.")
    if not KYCSubmission.objects.filter(user=user, status="APPROVED").exists():
        raise KYCApprovalRequired()


def _submit_application(model, *, user, **fields):
    """Lock the applicant to serialize duplicate submissions and eligibility checks."""
    try:
        with transaction.atomic():
            applicant = User.objects.select_for_update().get(pk=user.pk)
            _eligible_applicant(applicant)
            if model.objects.filter(user=applicant, status__in=["PENDING", "APPROVED"]).exists():
                raise ApplicationAlreadyActive()
            application = model.objects.create(user=applicant, **fields)
            from .services import log_security_event
            log_security_event(applicant, "application_submitted", applicant,
                               {"type": model._meta.model_name, "application_id": str(application.pk)})
            return application
    except IntegrityError as exc:
        # The partial unique constraint remains a backstop for concurrent writers.
        raise ApplicationAlreadyActive() from exc


def submit_agent_application(*, user, **fields):
    """Submit the agent-specific experience and location fields."""
    return _submit_application(AgentApplication, user=user, **fields)


def submit_owner_application(*, user, **fields):
    """Submit an owner's explanation after approved KYC."""
    return _submit_application(OwnerApplication, user=user, **fields)


@transaction.atomic
def review_kyc(*, submission_id, reviewer, decision, rejection_reason=None):
    """Apply one terminal identity decision and retain reviewer identity in the audit log."""
    _require_reviewer(reviewer, "verification.review")
    reason = _decision(decision, rejection_reason)
    try:
        # All review services lock applicant then submission/application to avoid lock inversion.
        user_id = KYCSubmission.objects.values_list("user_id", flat=True).get(pk=submission_id)
        applicant = User.objects.select_for_update().get(pk=user_id)
        submission = KYCSubmission.objects.select_for_update().get(pk=submission_id)
    except KYCSubmission.DoesNotExist:
        raise KYCSubmissionNotFound()
    if applicant.pk == reviewer.pk:
        raise PermissionDenied("You cannot review your own KYC submission.")
    if submission.status != "PENDING":
        raise KYCAlreadyReviewed()
    if decision == "APPROVED" and (not applicant.is_active or not applicant.email_verified):
        raise PermissionDenied("The applicant must have an active account and verified email.")
    submission.status = decision
    submission.rejection_reason = reason
    submission.reviewed_by = reviewer
    submission.reviewed_at = timezone.now()
    submission.save(update_fields=["status", "rejection_reason", "reviewed_by", "reviewed_at"])
    from .services import log_security_event
    log_security_event(reviewer, "kyc_reviewed", applicant,
                       {"submission_id": str(submission.pk), "decision": decision})
    return submission


def _grant_marketplace_role(*, user, reviewer, key):
    """Add one trusted marketplace role without replacing unrelated assignments."""
    from .services import log_security_event, revoke_all_tokens
    try:
        role = CustomAccountRole.objects.select_for_update().get(
            key=key, category="MARKETPLACE", is_system=True, is_active=True,
        )
    except CustomAccountRole.DoesNotExist:
        # Roll back approval as well: an approved application must always carry its grant.
        raise ValidationError({"role": "The required marketplace role is unavailable."})
    if not user.custom_roles.filter(pk=role.pk).exists():
        user.custom_roles.add(role)
        RoleAssignmentHistory.objects.create(user=user, role=role, role_key=role.key,
                                             role_name=role.name, action="ASSIGNED", actor=reviewer)
        revoke_all_tokens(user)
        log_security_event(reviewer, "marketplace_role_granted", user, {"role": key})


@transaction.atomic
def _review_application(model, *, application_id, reviewer, decision, rejection_reason=None):
    """Commit the decision, marketplace grant, session revocation, and audit together."""
    is_agent = model is AgentApplication
    _require_reviewer(reviewer, "agents.verify" if is_agent else "owners.review")
    reason = _decision(decision, rejection_reason)
    try:
        user_id = model.objects.values_list("user_id", flat=True).get(pk=application_id)
        applicant = User.objects.select_for_update().get(pk=user_id)
        application = model.objects.select_for_update().get(pk=application_id)
    except model.DoesNotExist:
        raise ApplicationNotFound()
    if applicant.pk == reviewer.pk:
        raise PermissionDenied("You cannot review your own application.")
    if application.status != "PENDING":
        raise ApplicationAlreadyReviewed()
    if decision == "APPROVED":
        # Eligibility may have changed since submission; check the locked current account.
        _eligible_applicant(applicant)
        _grant_marketplace_role(user=applicant, reviewer=reviewer,
                                key="agent" if is_agent else "property-owner")
    application.status = decision
    application.rejection_reason = reason
    application.reviewed_by = reviewer
    application.reviewed_at = timezone.now()
    application.save(update_fields=["status", "rejection_reason", "reviewed_by", "reviewed_at"])
    from .services import log_security_event
    log_security_event(reviewer, "application_reviewed", applicant,
                       {"application_id": str(application.pk), "type": model._meta.model_name, "decision": decision})
    return application


def review_agent_application(*, application_id, reviewer, decision, rejection_reason=None):
    """Approve/reject an agent request using the agent-review permission."""
    return _review_application(AgentApplication, application_id=application_id, reviewer=reviewer,
                               decision=decision, rejection_reason=rejection_reason)


def review_owner_application(*, application_id, reviewer, decision, rejection_reason=None):
    """Approve/reject an owner request using the independent owner-review permission."""
    return _review_application(OwnerApplication, application_id=application_id, reviewer=reviewer,
                               decision=decision, rejection_reason=rejection_reason)
