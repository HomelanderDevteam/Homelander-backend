# Stable API errors for expected account failures.
from rest_framework import status
from rest_framework.exceptions import APIException


# Return the same credential error for unknown users and incorrect passwords.
class InvalidCredentials(APIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "Invalid phone number, email or password."
    default_code = "invalid_credentials"


# Report deactivation only after the supplied password has been verified.
class AccountDisabled(APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "This account has been deactivated. Please contact support."
    default_code = "account_disabled"


# Represent a uniqueness conflict, including concurrent account writes.
class DuplicateAccount(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "An account with these details already exists."
    default_code = "duplicate_account"

# Report that a pending or approved submission already exists.
class KYCAlreadyActive(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "You already have a KYC submission that is pending or approved."
    default_code = "kyc_already_active"
