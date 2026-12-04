from rest_framework import status
from rest_framework.exceptions import APIException


class InvalidCredentials(APIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "Invalid phone number, email or password."
    default_code = "invalid_credentials"


class AccountDisabled(APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "This account has been deactivated. Please contact support."
    default_code = "account_disabled"


class DuplicateAccount(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "An account with these details already exists."
    default_code = "duplicate_account"

class KYCAlreadyActive(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "You already have a KYC submission that is pending or approved."
    default_code = "kyc_already_active"
class KYCSubmissionNotFound(APIException):
    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "KYC submission not found."
    default_code = "kyc_not_found"


class KYCAlreadyReviewed(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "This KYC submission has already been reviewed."
    default_code = "kyc_already_reviewed"

class ApplicationAlreadyActive(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "You already have an active application of this type."
    default_code = "application_already_active"


class ApplicationNotFound(APIException):
    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "Application not found."
    default_code = "application_not_found"


class ApplicationAlreadyReviewed(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "This application has already been reviewed."
    default_code = "application_already_reviewed"


class KYCApprovalRequired(APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "You must have approved KYC before submitting this application."
    default_code = "kyc_approval_required"