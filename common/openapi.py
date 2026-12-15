"""Team-facing schema enrichment shared by the live Swagger UI and exported OpenAPI files.

Serializers and route decorators remain the source of request/response structures.
This hook adds navigation, illustrative payloads, and the errors used across APIViews.
"""
from copy import deepcopy


TAGS = [
    ("Health", "Public connectivity check."),
    ("Authentication", "Register and log in using email/phone/public ID; Google authentication and browser CSRF bootstrap."),
    ("Email Verification", "Registration sends email; unverified accounts use public resend. POST emailed uid/token to confirm before login."),
    ("Password Recovery", "Public reset request and single-use confirmation. Responses do not disclose whether an email exists."),
    ("Profile and Sessions", "Read/update your own profile, change password, refresh and log out. Email/role/password changes can revoke sessions."),
    ("Account Administration", "Super Admin manages administrators, promotions and status. Normal-user access follows users.view/users.manage_status."),
    ("Roles and Permissions", "Super Admin creates/assigns custom roles; assignments replace the target account's complete assignment list."),
    ("Audit History", "Super Admin-only security events and role assignment history."),
    ("KYC", "Verified accounts submit private identity documents (up to five files, 5 MB each) and inspect their own status."),
    ("KYC Review", "Super Admin or explicitly scoped Admin reviews identity records; verification.review is required for private document access."),
    ("Applications", "Approved KYC precedes agent/owner applications. Reviewers need agents.verify or owners.review; approval awards a marketplace role and revokes old sessions."),
    ("Properties", "Public published listings only. Price filters/order require a currency; street addresses and moderation notes are private."),
    ("My Properties", "Eligible owners/agents manage drafts. DRAFT/REJECTED are editable; publication requires staff approval."),
    ("Agent Authorizations", "Owners authorize agents; delegated access applies only to assigned listings and ends on revocation."),
    ("Property Photos", "JPG/PNG only, up to 5 MB and 20 megapixels; ten photos per listing. Draft previews require authentication."),
    ("Property Moderation", "properties.view plus the relevant approve/reject/archive scope; authors cannot self-publish. Super Admin has full moderation access."),
    ("Waitlist", "Public, idempotent signup; duplicate membership is not disclosed."),
]


# These are illustrative local-test values, never account records or real credentials.
EXAMPLES = {
    ("/api/v1/auth/register/", "post"): {"first_name": "Ada", "last_name": "Obi", "email": "ada@example.com", "password": "Example-Strong-Pass-123!", "password_confirm": "Example-Strong-Pass-123!"},
    ("/api/v1/auth/login/", "post"): {"identifier": "ada@example.com", "password": "Example-Strong-Pass-123!"},
    ("/api/v1/auth/admin/login/", "post"): {"identifier": "reviewer@example.com", "password": "Example-Strong-Pass-123!"},
    ("/api/v1/auth/super-admin/login/", "post"): {"identifier": "root@example.com", "password": "Example-Strong-Pass-123!"},
    ("/api/v1/auth/email/verification/resend/", "post"): {"email": "ada@example.com"},
    ("/api/v1/auth/email/verification/confirm/", "post"): {"uid": "<uid-from-verification-email>", "token": "<verification-token>"},
    ("/api/v1/auth/email/verify/", "post"): {"uid": "<uid-from-verification-email>", "token": "<verification-token>"},
    ("/api/v1/auth/password/reset/", "post"): {"email": "ada@example.com"},
    ("/api/v1/auth/password/reset/request/", "post"): {"email": "ada@example.com"},
    ("/api/v1/auth/password/reset/confirm/", "post"): {"uid": "<uid-from-reset-email>", "token": "<reset-token>", "new_password": "Replacement-Strong-Pass-456!", "new_password_confirm": "Replacement-Strong-Pass-456!"},
    ("/api/v1/auth/token/refresh/", "post"): {"refresh": "<latest-refresh-token>"},
    ("/api/v1/auth/logout/", "post"): {"refresh": "<latest-refresh-token>"},
    ("/api/v1/auth/password/change/", "post"): {"old_password": "Example-Strong-Pass-123!", "new_password": "Replacement-Strong-Pass-456!", "new_password_confirm": "Replacement-Strong-Pass-456!"},
    ("/api/v1/auth/google/", "post"): {"id_token": "<real-google-id-token-for-configured-client>"},
    ("/api/v1/auth/me/", "patch"): {"first_name": "Adaeze"},
    ("/api/v1/auth/admins/", "post"): {"first_name": "Review", "last_name": "Officer", "email": "reviewer@example.com", "password": "Example-Strong-Pass-123!"},
    ("/api/v1/auth/super-admins/", "post"): {"first_name": "Second", "last_name": "Root", "email": "second-root@example.com", "password": "Example-Strong-Pass-123!"},
    ("/api/v1/auth/roles/", "post"): {"name": "Property Reviewer", "category": "OPERATIONAL", "permissions": ["properties.view", "properties.approve", "properties.reject", "properties.archive"]},
    ("/api/v1/applications/agent/", "post"): {"experience": "Two years assisting property clients.", "application_details": "I would like to become an agent.", "country": "Nigeria", "state": "Lagos", "postal_code": "100001"},
    ("/api/v1/applications/owner/", "post"): {"application_details": "I would like to list my property."},
    ("/api/v1/properties/my/", "post"): {"title": "Three-bedroom apartment", "description": "Bright apartment with parking.", "listing_type": "SALE", "property_type": "APARTMENT", "price": "25000000.00", "currency": "NGN", "address": "10 Example Street", "city": "Lagos", "state": "Lagos", "country": "Nigeria", "bedrooms": 3, "bathrooms": 2, "amenities": ["Parking", "Water"]},
    ("/api/v1/waitlist/", "post"): {"email": "ada@example.com", "full_name": "Ada Obi", "interested_as": "BUYER"},
}


def _tag(path):
    """Group related routes without changing their operation IDs or runtime behavior."""
    if path == "/api/health/":
        return "Health"
    if path.startswith("/api/v1/applications/"):
        return "Applications"
    if path.startswith("/api/v1/properties/"):
        if "/staff/" in path:
            return "Property Moderation"
        if "/photos/" in path or "/media/" in path:
            return "Property Photos"
        if "/authorizations/" in path:
            return "Agent Authorizations"
        return "My Properties" if "/my/" in path else "Properties"
    if path.startswith("/api/v1/waitlist/"):
        return "Waitlist"
    if "/kyc/admin/" in path:
        return "KYC Review"
    if "/kyc/" in path:
        return "KYC"
    if "/email/" in path:
        return "Email Verification"
    if "/password/reset/" in path:
        return "Password Recovery"
    if any(part in path for part in ["/roles/", "/permissions/", "/access-roles/"]):
        return "Roles and Permissions"
    if "/audit/" in path or "/role-assignments/history/" in path:
        return "Audit History"
    if any(part in path for part in ["/admins/", "/super-admins/", "/users/"]):
        return "Account Administration"
    if any(part in path for part in ["/me/", "/token/refresh/", "/logout/", "/password/change/"]):
        return "Profile and Sessions"
    return "Authentication"


def _body_examples(path, method):
    """Provide valid JSON shapes with visibly replaceable tokens and UUID placeholders."""
    if (path, method) in EXAMPLES:
        return {"Example": {"value": deepcopy(EXAMPLES[(path, method)])}}
    uuid = "11111111-1111-4111-8111-111111111111"
    if method == "post" and path.endswith("/review/"):
        reason_key = "reason" if path.startswith("/api/v1/properties/") else "rejection_reason"
        return {"Approve": {"value": {"decision": "APPROVED"}},
                "Reject": {"value": {"decision": "REJECTED", reason_key: "Please correct the submitted information."}}}
    if method == "post" and path.endswith("/archive/"):
        return {"Archive": {"value": {"reason": "Listing information needs correction."}}}
    if method == "post" and path.endswith(("/agent/", "/authorizations/")) and path.startswith("/api/v1/properties/"):
        return {"AuthorizeOrAssign": {"value": {"agent_id": uuid}}}
    if method == "patch":
        if "/access-roles/" in path:
            value = {"role_ids": [uuid]}
        elif path.endswith("/role/"):
            value = {"role": "ADMIN"}
        elif "/roles/" in path:
            value = {"description": "Updated role description", "permissions": ["users.view"]}
        elif "/properties/my/" in path:
            value = {"price": "26000000.00", "description": "Updated description."}
        else:
            value = {"is_active": False}
        return {"Update": {"value": value}}
    return None


def enrich_schema(result, generator, request, public):
    """Enhance the generated contract; no database records or environment secrets are read."""
    result["tags"] = [{"name": name, "description": description} for name, description in TAGS]
    result["components"]["schemas"]["ApiError"] = {
        "type": "object", "additionalProperties": True,
        "description": "Errors contain detail text, field-name arrays, or JWT error metadata. Inspect the HTTP status and supplied fields.",
    }
    descriptions = {
        "400": "Invalid input, incomplete submission, or an invalid/expired email link.",
        "401": "Authentication is missing, expired, revoked, or invalid.",
        "403": "Email verification, account eligibility, ownership consent, or the required permission is missing; browser CSRF validation can also fail.",
        "404": "Record does not exist or is not visible to this caller.",
        "409": "Duplicate active record or an operation blocked by the current workflow state.",
        "429": "The configured request rate limit was reached; wait before retrying.",
    }
    summaries = {"/api/v1/auth/login/": "Log in using email, phone number or public account ID",
                 "/api/v1/auth/admin/login/": "Log in as an Admin",
                 "/api/v1/auth/super-admin/login/": "Log in as a Super Admin",
                 "/api/v1/auth/email/verify/": "Verify an emailed link and start a session"}
    for path, path_item in result["paths"].items():
        for method, operation in path_item.items():
            if method not in ["get", "post", "patch", "put", "delete"]:
                continue
            operation["tags"] = [_tag(path)]
            if path in summaries:
                operation["summary"] = summaries[path]
            # Spell out mandatory scope semantics next to every staff operation.
            note = ""
            if "/properties/staff/" in path:
                note = "Requires Super Admin or properties.view. Review additionally requires properties.approve or properties.reject; archival additionally requires properties.archive. Authors cannot self-review."
            elif "/kyc/admin/" in path:
                note = "Requires Super Admin or an active verified Admin with verification.review. Private files are not publicly accessible."
            elif "/applications/admin/" in path:
                note = "Requires Super Admin or an active verified Admin with agents.verify and/or owners.review. Combined lists include only authorized types; approval grants the relevant marketplace role and revokes the applicant's old sessions."
            if note:
                operation["description"] = (operation.get("description", "") + "\n\n" + note).strip()
            examples = _body_examples(path, method)
            if examples:
                for media, content in operation.get("requestBody", {}).get("content", {}).items():
                    if media == "application/json":
                        content["examples"] = examples
            responses = operation.setdefault("responses", {})
            codes = set()
            if path != "/api/health/":
                if operation.get("security") and any(operation["security"]):
                    codes.update(["401", "403"])
                if "{" in path:
                    codes.add("404")
                if method in ["post", "patch", "put"] or (method == "get" and (operation.get("parameters") or path.endswith("/"))):
                    codes.add("400")
                workflow_conflict = (
                    (method == "post" and (path.endswith("/register/") or path == "/api/v1/auth/kyc/"))
                    or (method == "post" and path.startswith("/api/v1/applications/"))
                    or (method == "delete" and "/auth/roles/{" in path)
                    or (path.startswith("/api/v1/properties/") and (
                        (method == "patch" and "/my/" in path)
                        or (method == "post" and path.endswith(("/submit/", "/reopen/", "/photos/", "/review/")))
                        or (method == "delete" and "/photos/" in path)
                    ))
                )
                if workflow_conflict:
                    codes.add("409")
                if path.endswith("login/") or path.endswith("/google/"):
                    codes.update(["401", "403"])
                if path.endswith("/token/refresh/"):
                    codes.add("401")
                if method in ["post", "patch", "put", "delete"] and not path.startswith("/api/v1/waitlist/"):
                    # Browser public endpoints also reject requests that fail CSRF checks.
                    codes.add("403")
                if method == "post" and any(part in path for part in ["login/", "/register/", "/password/", "/email/", "/google/", "/token/refresh/", "/photos/", "/waitlist/"]):
                    codes.add("429")
            for code in sorted(codes):
                responses.setdefault(code, {"description": descriptions[code], "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/ApiError"},
                }}})
            if method in ["post", "patch", "put", "delete"] and not path.startswith("/api/v1/waitlist/"):
                operation.setdefault("parameters", []).append({
                    "name": "X-CSRFToken", "in": "header", "required": False,
                    "schema": {"type": "string"},
                    "description": "Required for browser/Origin or cookie-authenticated unsafe requests. GET /api/v1/auth/csrf/ first. Not required for ordinary Postman Bearer requests without browser cookies/Origin.",
                })
    return result
