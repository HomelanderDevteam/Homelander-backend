# HomeLander Backend

Django + Django REST Framework + PostgreSQL, built as a **modular monolith**: one project, one database, one app per feature.

**Built so far:** email/Google authentication, profiles, KYC, owner/agent applications, scoped roles, audit events, a public waitlist, and property listings with owner-authorized agents and staff moderation.
**Next:** enquiries/chat, individual property verification, payments, and commissions.

**Property API:** [Every endpoint, request body, response, and test workflow](apps/properties/README.md).

**Team Swagger/OpenAPI:** [Sharing instructions and regeneration](docs/README.md) · [YAML contract](docs/openapi.yaml) · [JSON contract](docs/openapi.json).

---

## 1. Run it on your computer

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
python manage.py migrate
python manage.py createsuperuser     # asks for email, first name, last name, password
python manage.py runserver 0.0.0.0:8000
```

- API docs for the frontend (Swagger, try requests in the browser): http://localhost:8000/api/docs/
- Staff admin: http://localhost:8000/admin/  (log in with the email)
- Health check: http://localhost:8000/api/health/
- Run the tests: `python manage.py test apps`

With no `DATABASE_URL` it uses a local SQLite file. Set `DATABASE_URL` to use PostgreSQL (the tests also pass on PostgreSQL).

**Connecting a Flutter app:** Android emulator uses `http://10.0.2.2:8000`; a real phone on the same Wi-Fi uses your computer's IP (for example `http://192.168.1.20:8000`); iOS simulator uses `http://localhost:8000`.

---

## 2. Folder structure

```
homelander_backend/
├── manage.py
├── requirements.txt
├── .env.example              copy to .env (never commit .env)
├── render.yaml, Procfile     hosting files
├── config/                   project settings, not a feature
│   ├── settings/
│   │   ├── base.py           shared settings
│   │   ├── dev.py            local development
│   │   └── prod.py           hosted / production
│   └── urls.py               one include() line per feature app
├── common/                   small helpers shared by all features
│   ├── models.py             BaseModel: UUID id + created_at + updated_at
│   ├── phone.py              phone number cleaning (+234 format)
│   └── views.py              /api/health/
└── apps/                     ONE FOLDER PER FEATURE
    └── accounts/             authentication (first feature)
        ├── models.py         the tables
        ├── managers.py       how users are created
        ├── selectors.py      read-only queries ("find a user by email")
        ├── services.py       the business actions (register_user, login_user, ...)
        ├── serializers.py    check incoming data, shape outgoing data
        ├── views.py          thin: receive request, call service, return response
        ├── urls.py           the feature's web addresses
        ├── admin.py          staff admin screens
        ├── backends.py       lets Django log in with email
        ├── exceptions.py     clear error types
        ├── tests/            automated tests
        └── migrations/       database change history
```

**How one request flows:** `urls.py` -> `views.py` -> `serializers.py` (validate) -> `services.py` (rules and work) -> `models.py` (database) -> `serializers.py` (shape the answer).

**Rules that keep it a modular monolith**
1. Every feature is its own app under `apps/`. Its tables, rules and URLs stay inside it.
2. Rules live in `services.py`, never in views or serializers.
3. Another app may use a feature through its `services.py` / `selectors.py`, not by reaching into its views or serializers.
4. Cross-app database links (ForeignKey) are fine; do not import another app's views.

### Adding the next feature (example: `kyc`)
1. `mkdir apps/kyc && python manage.py startapp kyc apps/kyc`
2. In `apps/kyc/apps.py` set `name = "apps.kyc"` and `label = "kyc"`.
3. Add `"apps.kyc"` to `LOCAL_APPS` in `config/settings/base.py`.
4. Models inherit `common.models.BaseModel`. Add `services.py`, `selectors.py`, `serializers.py`, `views.py`, `urls.py`, `tests/`.
5. Add `path("api/v1/kyc/", include("apps.kyc.urls"))` to `config/urls.py`.
6. `python manage.py makemigrations kyc && python manage.py migrate`

---

## 3. Authentication API (for the frontend)

Base path: `/api/v1/auth/`. Send JSON. Protected endpoints need the header `Authorization: Bearer <access token>`.

| Method | Path | Needs login | What it does |
|---|---|---|---|
| POST | `register/` | no | Create account and send verification email. Returns `201` |
| POST | `login/` | no | Log in after email verification |
| POST | `token/refresh/` | no | Exchange refresh token for new tokens |
| POST | `logout/` | no | Blacklist the refresh token |
| GET | `me/` | yes | My profile |
| PATCH | `me/` | yes | Update first name, last name, email |
| POST | `password/change/` | yes | Change password, log out other devices |

### Register
```json
POST /api/v1/auth/register/
{ "first_name": "Ada", "last_name": "Obi", "phone_number": "08012345678",
  "email": "ada@example.com",            // required; phone_number is optional
  "password": "Sup3r-Secret-Pass", "password_confirm": "Sup3r-Secret-Pass" }
```
Response `201` (no session until email is verified):
```json
{
  "detail": "Account created. Check your email to verify it before signing in.",
  "user": {
    "id": "uuid",
    "user_id": "HML-USR-000001",
    "role": "USER",
    "first_name": "Ada",
    "last_name": "Obi",
    "full_name": "Ada Obi",
    "phone_number": "+2348012345678",
    "email": "ada@example.com",
    "email_verified": false,
    "is_staff": false,
    "is_active": true,
    "date_joined": "...",
    "custom_roles": []
  }
}
```
Phone numbers can be typed as `08012345678`, `+2348012345678`, `0801 234 5678` and are stored as `+2348012345678`.

### Login
```json
POST /api/v1/auth/login/
{ "email": "ada@example.com", "password": "Sup3r-Secret-Pass" }
```
Use `email` or `identifier` (email, phone or public user ID). After verification, login returns the user profile plus `access` and `refresh` for native clients.

### Refresh, logout
```json
POST /api/v1/auth/token/refresh/   { "refresh": "<refresh token>" }   ->  { "access": "...", "refresh": "..." }
POST /api/v1/auth/logout/          { "refresh": "<refresh token>" }   ->  { "detail": "Logged out." }
```
The refresh token **rotates**: each refresh returns a new one and the old one stops working. Always store the newest.

### Errors
| Status | Meaning | Body |
|---|---|---|
| 400 | Invalid data | `{ "phone_number": ["..."], "password": ["..."] }` (field name -> messages) |
| 401 | Not logged in, bad token, wrong login | `{ "detail": "..." }` |
| 403 | Account deactivated, email unverified, or permission denied | `{ "detail": "..." }` |
| 409 | Duplicate account (race) | `{ "detail": "..." }` |
| 429 | Too many attempts, slow down | `{ "detail": "..." }` |

### What the frontend should do
1. After email verification and login, store `access` and `refresh` in secure storage (Flutter: `flutter_secure_storage`).
2. Send `Authorization: Bearer <access>` on every protected request.
3. On a `401` from a protected endpoint: call `token/refresh/` once, save the new tokens, repeat the request. If refresh also returns `401`, send the user to the login screen.
4. On logout: call `logout/` with the refresh token, then delete both tokens locally.
5. Token lifetimes: access 30 minutes, refresh 7 days (set in `.env`).

---

## 4. Put it online for development

**Fastest (no deploy):** run `python manage.py runserver 0.0.0.0:8000` and share it through a tunnel such as ngrok (`ngrok http 8000`) or a Cloudflare quick tunnel. The URL works until you stop the tunnel.

**Stable URL: Render** (the blueprint uses a paid web service and persistent KYC disk; check current pricing before deploying):
1. Push this folder to a GitHub repository.
2. Render dashboard -> New -> Blueprint -> choose the repo (it reads `render.yaml`).
3. When asked, enter `ADMIN_EMAIL` and `ADMIN_PASSWORD` (creates your first admin automatically).
4. Open `https://<your-service>.onrender.com/api/docs/`.

Other hosts (Railway, Fly.io, a VPS) work too: set `DJANGO_SETTINGS_MODULE=config.settings.prod`, `SECRET_KEY`, `DATABASE_URL`, and use the `Procfile` command.

---

## 5. Decisions made for tonight (change them in one place)

| Decision | Chosen for now | Where to change |
|---|---|---|
| Login ID | Email, phone number, or public account ID | `accounts/services.py` |
| Phone verification (SMS code) | Not yet (needs an SMS provider) | next step |
| Token lifetimes | 30 min / 7 days | `.env` |
| Guest browsing | Every endpoint needs login unless marked public | `REST_FRAMEWORK` in `base.py` |
| Roles | USER / ADMIN / SUPER_ADMIN plus scoped custom roles; marketplace roles follow approved applications | `accounts/models.py`, `accounts/access_control.py` |


## Production storage and account upgrades

KYC uploads are private and staff downloads require permission. The Render blueprint now uses a paid Starter web service with a persistent 1 GB disk mounted at `/var/data/private_media`. Review the hosting cost before applying the blueprint. Other hosts must set `MEDIA_ROOT` to a persistent private volume. Back up that volume with the database; the disk is not a backup. Existing local uploads must be copied into the new volume before switching storage.

Migration accounts.0004 stops if legacy users have missing emails. Supply their verified, unique email addresses using the previous application version or an operator database update, then rerun migrations. It never invents emails or deletes users. If 0004 was already applied, its new guard will not run again.

Password changes invalidate old access and refresh tokens immediately. Enabling this check also invalidates previously issued access tokens that lack the password claim; clients must sign in again after this upgrade.

KYC accepts up to five files, each at most 5 MB. Image and PDF parsers check file content and reject unreadable or encrypted documents. Parsing is validation, not malware scanning.

The current API requires email, accepts an optional phone number, and logs in with `{"email": "ada@example.com", "password": "..."}`. Google login is `POST /api/v1/auth/google/` with `id_token`; KYC is `GET/POST /api/v1/auth/kyc/`; the public waitlist is `POST /api/v1/waitlist/`.

## Email verification and password recovery

Registration sends a verification email and returns the user profile without login tokens. The profile includes the read-only `email_verified` flag. Unverified accounts must confirm their email before login, and both KYC endpoints require a verified current address. Changing the email clears verification, revokes sessions, and sends a new link. Google authentication verifies only an address matching Google's verified email claim. Migration 0005 initially marks legacy accounts unverified; the later role migrations preserve whatever verification status they already have.

All paths below are relative to `/api/v1/auth/` and accept POST requests:

| Path | Authentication | Request |
|---|---|---|
| `email/verification/send/` | Bearer token | Empty body; sends to the current account's stored email |
| `email/verification/resend/` | Public | `{"email": "ada@example.com"}`; generic response for unknown/verified accounts |
| `email/verification/confirm/` | Emailed credential | `{"uid": "...", "token": "..."}` |
| `password/reset/` | Public | `{"email": "ada@example.com"}` |
| `password/reset/confirm/` | Emailed credential | `{"uid": "...", "token": "...", "new_password": "...", "new_password_confirm": "..."}` |

Configure `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `EMAIL_USE_SSL`, and `DEFAULT_FROM_EMAIL` for your SMTP provider. Enable either TLS or SSL according to that provider's instructions. Development uses Django's console backend; tests use an in-memory mailbox. Never commit SMTP passwords. Mail failures are logged without tokens and do not roll back registration; the user can request another verification email.

Set `EMAIL_VERIFICATION_URL` and `PASSWORD_RESET_URL` to your actual frontend pages (HTTPS in production). Emails append `uid` and `token` query parameters. The frontend must display a confirmation or password form and POST those values to the appropriate API. The backend does not consume a link through GET, which avoids mail scanners accidentally confirming it. These frontend pages are not included in this backend repository.

Links expire after `EMAIL_TOKEN_TIMEOUT_SECONDS` (default 3600). Verification and reset tokens have different signing purposes and cannot be substituted. Verification links stop working after confirmation or email/password changes. Reset links stop working after a successful reset, email/password changes, or a later login. Password reset validates password strength, revokes existing sessions, and requires the user to log in again; it does not mark email verified. Google-only users continue signing in through Google. Unknown and ineligible accounts receive the same reset request response with no email sent.

Resends are limited to five per hour per authenticated user or public client; reset requests are limited to five per hour per anonymous client, and confirmation attempts to twenty per hour. These use Django's configured cache; use a shared cache across production workers for consistent counters. Run `python manage.py migrate` before serving the new code.

## Account roles and custom dashboard authentication

The integrated role branch includes both PR 2 and PR 3. Accounts have `USER`, `ADMIN`, or `SUPER_ADMIN` levels plus stable public IDs such as `HML-USR-000001`. Django's staff and superuser flags follow the account level. Custom roles are additional assignments: marketplace roles apply to normal users, operational roles apply to Admins, and custom roles may apply to either. Super Admins manage roles and assignments; changes invalidate existing sessions and are audited.

`POST /api/v1/auth/login/` accepts `identifier` (email, phone, or public ID) and `password`. The original `email` field is also accepted for compatibility. Shared login accepts any account level and returns the actual backend role. Dedicated `admin/login/` and `super-admin/login/` reject a mismatched level. Unverified accounts receive 403: use the public `email/verification/resend/` endpoint when the first email is lost. `email/verification/confirm/` verifies without signing in; the role branch's `email/verify/` alias verifies and issues a session. Both use the same single-use verification token. `password/reset/request/` aliases the existing reset request; confirmation remains `password/reset/confirm/` with `new_password` and `new_password_confirm`.

Native/Postman clients without an Origin header receive access and refresh tokens in JSON and send `Authorization: Bearer <access>`. Browser clients sending an Origin use HttpOnly cookies. First GET `/api/v1/auth/csrf/`, retain the CSRF cookie, and send the returned `csrfToken` as `X-CSRFToken` on unsafe requests, including login. Send cookies using credentials mode. Configure `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`, `FRONTEND_BASE_URL`, and cookie security for the dashboard. Production requires explicit origins, SMTP configuration, and a deployed frontend URL. Refreshing or logging out using a cookie requires CSRF even when a client omits Origin.

Super Admin endpoints under `/api/v1/auth/` include `admins/`, `super-admins/`, `roles/`, `permissions/`, `users/<uuid>/role/`, `users/<uuid>/access-roles/`, `role-assignments/history/`, and `audit/`. User viewing/status management is controlled by `users.view` and `users.manage_status`. Admins without operational role assignments retain the branch's legacy ability to manage normal users; operational assignments replace that fallback, and disabling such an assignment does not expand access. Application/KYC scopes are described below; other catalog permissions describe future modules and remain unavailable for assignment.

Migrations 0006–0010 extend the already deployed `0005_user_email_verified`, backfill public IDs/account levels from existing Django flags, and seed roles and permissions. Do not fake these migrations or replace an already applied 0005 migration. Back up the database before upgrading. Migrations 0011–0012 add the PR 1 application tables and enable the implemented review scopes.

## Owner and agent applications (PR 1)

The flow is: register, verify email, log in, upload KYC, obtain staff KYC approval, then apply as an owner or agent. Submission and approval both require an active, email-verified `USER` account and approved KYC. An Admin or Super Admin cannot acquire a marketplace role through this application workflow.

| Method | Endpoint | Purpose |
|---|---|---|
| GET/POST | `/api/v1/applications/agent/` | List your applications or submit experience, application details, country, state, postal code |
| GET/POST | `/api/v1/applications/owner/` | List your applications or submit application details |
| GET | `/api/v1/applications/admin/` | List authorized application types; optional `type=agent/owner` and `status=PENDING/APPROVED/REJECTED` filters |
| POST | `/api/v1/applications/admin/<agent-or-owner>/<application-uuid>/review/` | Submit `decision` and, for rejection, `rejection_reason` |
| GET | `/api/v1/auth/kyc/admin/pending/` | List pending identities with applicant details and protected document download paths |
| POST | `/api/v1/auth/kyc/admin/<submission-uuid>/review/` | Approve or reject KYC with the same decision payload |
| GET | `/api/v1/auth/kyc/admin/documents/<document-uuid>/` | Download private evidence with reviewer authentication and permission |

Super Admins may review all types. Other reviewers must be active, email-verified Admins assigned an active role granting the relevant permission: `verification.review` for KYC, `agents.verify` for agents, or `owners.review` for owners. Staff status alone and the legacy Admin user-management fallback grant no review authority. Lists are scoped by type, and reviewers cannot review themselves. The existing Verification Officer template receives `verification.review`; a Super Admin can create operational roles for agent/owner reviewers using the roles API.

Approving an agent application adds the existing `agent` marketplace role; approving an owner adds `property-owner`. Account level stays `USER`, unrelated roles are retained, assignment history and review audit events are recorded, and existing sessions are revoked when the new role is granted. The applicant must log in again to continue. These changes happen in one transaction: an unavailable/disabled system role prevents approval rather than leaving a decision without its role grant. `property-owner` represents an accepted owner application; it does not assert verification of a particular property listing.

Only one pending or approved application of each type is allowed per user. Rejection requires a reason and permits a new application. Completed decisions are terminal. Django admin uses the same scoped review services and keeps applicant evidence read-only. Public KYC responses still contain no file URLs; only authorized reviewers receive protected download routes. Configure migrations and reviewer roles before using these endpoints.


## Property listing endpoints - complete reference

Local base URL: `http://127.0.0.1:8000/api/v1/properties/`.
Run `python manage.py migrate` and `python manage.py runserver` first. Swagger is at `/api/docs/`.

### Accounts and workflow

An owner needs an active, email-verified `USER` account, approved KYC, and the active system `property-owner` marketplace role. An agent needs the equivalent `agent` role. These are awarded by the existing application workflow. Both roles remain normal user accounts, never Admins.

Owners may create their own drafts. To create on behalf of an owner, an agent must first receive authorization from that owner. This authorization allows creating properties for the owner and managing only listings assigned to that agent. It does not give access to every listing belonging to the owner. Owners retain ownership and can revoke authorization or remove the assignment.

The state flow is:

```text
DRAFT -> PENDING -> PUBLISHED
                  -> REJECTED -> edit -> PENDING
DRAFT/PENDING/REJECTED/PUBLISHED -> ARCHIVED -> reopen -> DRAFT
```

Only drafts and rejected listings can be edited or have photos added/removed. Published changes require archive, reopen, edit, submit, and another approval. Archival is a soft removal: records, photos, and review history are retained. Revoking an agent does not delete or transfer the owner's listings.

Public browsing shows only published listings whose owners remain eligible. Private street addresses, ownership IDs, rejection reasons, and review history are not public. Photo URLs are protected API routes, not raw storage paths, and become unavailable publicly when the listing is archived or its owner becomes ineligible.

For Postman, omit `Origin` and use Authorization > Bearer Token. Public endpoints need no token. Browser clients use the existing HttpOnly-cookie/CSRF flow. UUID placeholders below are the API record's `id`, not public account IDs such as `HML-USR-000001`.

### Content and common responses

Create/update JSON accepts:

| Field | Meaning |
|---|---|
| `title` | Required at creation; up to 200 characters |
| `description` | Up to 10,000 characters; required before submission |
| `listing_type` | `SALE` (default) or `RENT` |
| `property_type` | `HOUSE`, `APARTMENT`, `LAND`, or `COMMERCIAL` |
| `price` | Positive decimal string, e.g. `"25000000.00"`; required for submission |
| `currency` | `NGN` (default) or `USD` |
| `rent_period` | `MONTHLY`/`YEARLY` for rent; empty string for sale |
| `address`, `city`, `state`, `country` | Required before submission; `country` defaults to `Nigeria` |
| `bedrooms`, `bathrooms` | Integers from 0 to 100; default 0, allowing land/commercial listings |
| `area_sqm` | Optional positive decimal string |
| `amenities` | Up to 30 unique strings, at most 50 characters each |
| `owner_id` | Creation only: defaults to the actor; agents supply the authorized owner's UUID |
| `agent_id` | Optional at creation; subsequent assignment uses its dedicated endpoint |

Ownership, creator, status, review notes, and publication timestamps cannot be set through content edits. Prices are stored as decimals, never floats. `RENT` with no billing period can be saved as a draft but cannot be submitted. Switching to `SALE` requires clearing `rent_period`.

Private create/detail/update/action responses use this shape (generated IDs/timestamps vary):

```json
{
  "id": "<listing-uuid>",
  "title": "Three-bedroom apartment",
  "description": "Bright apartment with parking.",
  "listing_type": "SALE",
  "property_type": "APARTMENT",
  "price": "25000000.00",
  "currency": "NGN",
  "rent_period": "",
  "city": "Lagos",
  "state": "Lagos",
  "country": "Nigeria",
  "bedrooms": 3,
  "bathrooms": 2,
  "area_sqm": "120.00",
  "amenities": ["Parking", "Water"],
  "photos": [],
  "published_at": null,
  "owner_id": "<owner-uuid>",
  "agent_id": null,
  "created_by_id": "<creator-uuid>",
  "address": "10 Example Street",
  "status": "DRAFT",
  "rejection_reason": "",
  "archived_reason": "",
  "submitted_at": null,
  "reviewed_at": null,
  "created_at": "<timestamp>",
  "updated_at": "<timestamp>",
  "reviews": []
}
```

Public responses contain the marketing fields above through `published_at`, but omit the subsequent private fields. All collection endpoints return:

```json
{"count": 1, "next": null, "previous": null, "results": []}
```

`results` contains the matching objects (20 per page); use `?page=2` for the next page. Invalid inputs return `400`; missing/expired login returns `401`; insufficient role/consent returns `403`; hidden or unrelated records return `404`; disallowed state transitions return `409`; excessive photo uploads return `429`.

### Every endpoint

#### 1. GET `/` — public browsing

No body or login. Returns `200` with paginated public listings. Filters: `listing_type`, `property_type`, `currency`, `city`, `state`, `country`, `min_price`, `max_price`, `min_bedrooms`, `search`, and `ordering=newest|price|-price`. Select a currency for any price filter or price ordering, so NGN and USD are not compared as equivalent amounts.

Example: `?listing_type=SALE&city=Lagos&currency=NGN&max_price=30000000&ordering=price`. Invalid enum/numeric/range filters return `400`.

#### 2. GET `/<listing-uuid>/` — public detail

No body or login. Returns `200` with the public listing, or `404` for drafts, pending, rejected, archived, ineligible-owner, or nonexistent listings. Knowing a draft UUID does not reveal it.

#### 3. GET `/my/` — managed listings

Owner/agent token, no body. Returns `200` with paginated private listings. Owners see their own records, including archived ones. Agents see only assigned listings with valid current authorization/eligibility. Optional `?status=DRAFT` or another valid state.

#### 4. POST `/my/` — create a draft

Owner token, JSON:

```json
{
  "title": "Three-bedroom apartment",
  "description": "Bright apartment with parking.",
  "listing_type": "SALE",
  "property_type": "APARTMENT",
  "price": "25000000.00",
  "currency": "NGN",
  "rent_period": "",
  "address": "10 Example Street",
  "city": "Lagos",
  "state": "Lagos",
  "country": "Nigeria",
  "bedrooms": 3,
  "bathrooms": 2,
  "area_sqm": "120.00",
  "amenities": ["Parking", "Water"]
}
```

Returns `201` with a private `DRAFT`. Only `title` is required to save an initial draft. For rent, use `"listing_type":"RENT"` and e.g. `"rent_period":"YEARLY"`.

An authorized agent uses the same body plus `"owner_id":"<owner-uuid>"`; the server assigns that agent and records the creator. An owner may supply `agent_id` only after authorizing that agent. Unapproved users, staff accounts, and unauthorized agents receive `403`.

#### 5. GET `/my/<listing-uuid>/` — private detail

Owner or currently authorized assigned agent token, no body. Returns `200` with private content and moderation history. Unrelated or revoked agents receive `404`.

#### 6. PATCH `/my/<listing-uuid>/` — content edit

Owner/authorized assigned agent token. Example body: `{"price":"26000000.00","description":"Updated description."}`. Returns `200` with private data. Only `DRAFT`/`REJECTED` are editable; other states return `409`. Ownership/assignment changes through this route return `400`.

#### 7. DELETE `/my/<listing-uuid>/` — archive

Owner/authorized assigned agent token, no body. Returns `204` with no body. The listing disappears from public browsing and its public photo routes immediately. Repeating archival is safe. This does not permanently delete evidence/history.

#### 8. POST `/my/<listing-uuid>/reopen/` — reopen for editing

Owner/authorized assigned agent token, no body. Returns `200` with `status:"DRAFT"` and cleared publication/review timestamps. Only `ARCHIVED` can be reopened; otherwise `409`. Previous review records remain. Reopening does not republish anything.

#### 9. POST `/my/<listing-uuid>/submit/` — submit for review

Owner/authorized assigned agent token, no body. Returns `200` with `status:"PENDING"` and `submitted_at`. Requires complete description/location, positive price, correct rent period, and at least one photo. Missing content returns field errors with `400`. Content and photos are frozen while pending.

#### 10. GET `/authorizations/` — inspect consent records

Authenticated, verified account token, no body. Returns `200` with paginated outgoing/incoming authorization records. Each has `id`, `owner_id`, `agent_id`, `is_active`, `created_at`, and `updated_at`. Revoked records remain visible to their parties.

#### 11. POST `/authorizations/` — grant consent

Owner token, body: `{"agent_id":"<agent-uuid>"}`. Returns `200` with the active authorization. Owner and agent must both have the relevant active marketplace role and approved KYC. Agents cannot authorize themselves. Regranting uses the existing authorization ID and sets it active.

#### 12. DELETE `/authorizations/<authorization-uuid>/` — revoke consent

The granting owner's token, no body. Returns `204`. Agents lose management/photo-preview access through this authorization. Owners keep their property records, and existing published content remains under the owner's control. Other users cannot revoke the record (`404`).

#### 13. POST `/my/<listing-uuid>/agent/` — assign/remove an agent

Owner token, body: `{"agent_id":"<authorized-agent-uuid>"}` or `{"agent_id":null}`. Returns `200` with the updated listing. Assignment can change without editing published content. Agents cannot reassign themselves or transfer ownership. Consent must already exist for a non-null agent.

#### 14. POST `/my/<listing-uuid>/photos/` — upload a photo

Owner/authorized assigned agent token. Postman Body > form-data: `image` as File and optional `caption` as Text. Let Postman generate multipart Content-Type. Use an actual readable JPG/PNG, at most 5 MB and 20 megapixels. Up to ten photos per listing; draft/rejected only. Images are resized to fit 2400x2400, stripped of metadata, and stored as JPEG.

Returns `201`: `{"id":"<photo-uuid>","caption":"Living room","url":"<private-preview-api-url>"}`. Fake files, oversized images, unsupported formats, and an eleventh photo return `400`. Rate limit is 30 uploads per hour per user.

#### 15. DELETE `/my/<listing-uuid>/photos/<photo-uuid>/` — remove a photo

Owner/authorized assigned agent token, no body. Returns `204`; bytes are removed after database commit. Draft/rejected only (`409` otherwise). A photo must belong to the specified listing.

#### 16. GET `/my/<listing-uuid>/photos/<photo-uuid>/file/` — private photo preview

Owner/authorized assigned agent token, no body. Returns `200 image/jpeg`. Unknown/unmanaged listing/photo pairs return `404`. Private URLs never expose KYC files or raw storage locations.

#### 17. GET `/media/<photo-uuid>/` — public photo

No body or login. Returns `200 image/jpeg` only while the associated listing is public; otherwise `404`. Responses use `Cache-Control: private, no-store` to avoid shared caches serving photos after removal. Public listing JSON uses this route.

#### 18. GET `/staff/` — moderation queue

Super Admin or active verified Admin with `properties.view`; no body. Returns `200` with paginated private listings, defaulting to `PENDING`. Use `?status=PUBLISHED`, `REJECTED`, `DRAFT`, or `ARCHIVED` to inspect another state.

#### 19. GET `/staff/<listing-uuid>/` — inspect for moderation

Same viewing permission, no body. Returns `200` with private content, owner/agent IDs, and review history. Photo links use staff preview routes. No moderation access is inferred from `is_staff` alone.

#### 20. GET `/staff/<listing-uuid>/photos/<photo-uuid>/file/` — moderation photo

Requires `properties.view` (or Super Admin), no body. Returns `200 image/jpeg` for an exact listing/photo match, even before publication. Does not grant write access.

#### 21. POST `/staff/<listing-uuid>/review/` — approve/reject

Requires `properties.view` and the decision-specific scope: `properties.approve` or `properties.reject` (Super Admin has both). Body: `{"decision":"APPROVED"}` or `{"decision":"REJECTED","reason":"Correct the price and description."}`.

Returns `200` with `status:"PUBLISHED"` or `"REJECTED"`. Approval rechecks owner eligibility and content readiness. Rejection requires a reason (`400` otherwise). Only `PENDING` can be reviewed (`409` otherwise). Owners, creators, and represented agents cannot review their own listings even after becoming staff. Every decision records review history and a security audit event.

#### 22. POST `/staff/<listing-uuid>/archive/` — staff takedown

Requires `properties.view` and `properties.archive` (or Super Admin). Body: `{"reason":"Listing information is misleading."}`. Returns `200` with `status:"ARCHIVED"` and a recorded archive reason. History is retained and the public listing/photos stop resolving.

### Recommended test order

1. Complete the existing owner/agent application approvals for two separate accounts, then log in again.
2. Assign the existing operational `property-manager` role to a separate Admin, or create a custom operational role containing the four property scopes. Log that reviewer in again after assignment.
3. Owner creates a sale draft, uploads a photo, and submits it.
4. Confirm that public browse/detail/photo endpoints cannot expose the pending property.
5. Staff inspects it and approves; confirm public browse/detail/photo access now works without a token.
6. Confirm published edits are blocked. Archive, reopen, edit, submit, and reject with a reason; correct and resubmit.
7. Owner authorizes a separate agent. Agent creates a rental draft using owner_id and uploads a photo.
8. Revoke the authorization and verify that the agent can no longer read/edit that assigned listing. Regranting restores delegated access if both accounts remain eligible.
9. Try private UUIDs with unrelated tokens, unscoped Admins, invalid files/prices, and duplicate review decisions. Confirm no permission bypass or public draft leakage.

This version does not implement bookings, payments, commissions, inquiries, geocoding, or proof of title for individual properties. KYC/application approval verifies account eligibility; staff moderation reviews the listing itself.


## Team review and local testing

### What to check on GitHub

The full property reference above includes every endpoint, required account/permission, request body, response, validation rule, and publication state. The implementation is in `apps/properties/`; account integration changes are in `apps/accounts/`. New property migrations create listing/delegation/photo/review records and activate the implemented staff permissions. Comments explain the ownership, consent, privacy, and moderation rules.

Useful files for reviewers:

- [Interactive Swagger / OpenAPI instructions](docs/README.md)
- [Complete OpenAPI YAML](docs/openapi.yaml) and [JSON](docs/openapi.json)
- [Property-only endpoint guide](apps/properties/README.md)
- [Property Postman collection](postman/HomeLander%20Properties.postman_collection.json)
- [Account, verification, KYC, roles and application Postman collection](postman/HomeLander%20Local.postman_collection.json)
- [Property workflow and authorization tests](apps/properties/tests.py)

GitHub displays the documentation and contract files. The interactive Swagger UI requires a running API: open your own local `/api/docs/`, or the deployed API's `/api/docs/`. A teammate's `127.0.0.1` URL points to that teammate's computer, not to your server.

### 1. Prepare a local checkout

After cloning the repository or pulling the latest main branch, run these commands from the project directory in PowerShell. If an environment already exists, activate it and continue from dependency installation.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` only for a new checkout; preserve an existing local `.env`. Use `DJANGO_SETTINGS_MODULE=config.settings.dev` for these local tests. With no DATABASE_URL, the project uses local SQLite. Do not use a production database for this walkthrough.

```powershell
python manage.py migrate
python manage.py check
python manage.py runserver
```

Keep the server terminal open. In development, verification and password reset emails print there instead of reaching real inboxes. Real email delivery requires SMTP configuration. Existing databases must be backed up before upgrades; if the legacy email migration reports missing addresses, resolve those records without deleting or inventing account emails.

Local URLs:

- API root: `http://127.0.0.1:8000`
- Swagger UI: `http://127.0.0.1:8000/api/docs/`
- Health check: `http://127.0.0.1:8000/api/health/` ? expected `200` with `{"status":"ok","database":"ok"}`

### 2. Create a local Super Admin

Set unused test credentials in your local `.env`. These are example values for development only:

```dotenv
ADMIN_EMAIL=root.test@example.com
ADMIN_PASSWORD=Example-Strong-Pass-123!
```

In a second activated terminal, run:

```powershell
python manage.py ensure_superuser
```

This creates an initially verified Super Admin. If the address already belongs to an ordinary account, the command refuses to promote it silently; choose an unused address or use an existing Super Admin.

Log in with POST `/api/v1/auth/super-admin/login/`:

```json
{
  "identifier": "root.test@example.com",
  "password": "Example-Strong-Pass-123!"
}
```

Expected: `200` with `user.role: "SUPER_ADMIN"`, `access`, and `refresh`. Save the access token for the review/setup requests below. Never copy real tokens into committed documentation or exported collections.

### 3. Set up an approved property owner

Use a fresh email for each run. In Postman, use Body > raw > JSON for JSON requests, omit Origin, clear authentication cookies for localhost/127.0.0.1, and select the correct Bearer token for each actor.

Register with POST `/api/v1/auth/register/`:

```json
{
  "first_name": "Owner",
  "last_name": "Tester",
  "email": "owner.test@example.com",
  "password": "Example-Strong-Pass-123!",
  "password_confirm": "Example-Strong-Pass-123!"
}
```

Expected: `201`, a user profile with `email_verified: false`, and no login tokens. Save the profile's `id` as the owner UUID.

| Step | Request | Body / action | Expected |
|---|---|---|---|
| Try login before verification | POST `/api/v1/auth/login/` | `{"identifier":"owner.test@example.com","password":"Example-Strong-Pass-123!"}` | `403` |
| Resend verification | POST `/api/v1/auth/email/verification/resend/` | `{"email":"owner.test@example.com"}` | `200`; eligible account's email prints in terminal |
| Confirm email | POST `/api/v1/auth/email/verification/confirm/` | `{"uid":"<from-email>","token":"<from-email>"}` | `200`, `{"detail":"Email verified."}` |
| Verify the same link again | Repeat confirmation | Same uid/token | `400`; link is single-use |
| Log in | POST `/api/v1/auth/login/` | Same login body | `200`; save owner access/refresh tokens |
| Submit KYC | POST `/api/v1/auth/kyc/` with owner token | form-data: `document_types=NATIONAL_ID` (Text), `documents` (File) | `201`; save submission UUID |
| Review KYC | POST `/api/v1/auth/kyc/admin/<submission-id>/review/` with Super Admin token | `{"decision":"APPROVED"}` | `200`, status APPROVED |
| Apply as owner | POST `/api/v1/applications/owner/` with owner token | `{"application_details":"I would like to list my property."}` | `201`; save application UUID |
| Approve owner application | POST `/api/v1/applications/admin/owner/<application-id>/review/` with Super Admin token | `{"decision":"APPROVED"}` | `200`; grants property-owner marketplace role |
| Log in again | POST `/api/v1/auth/login/` | Same owner credentials | `200`; replace owner tokens after the new role grant |
| Check the grant | GET `/api/v1/auth/me/` with fresh owner token | No body | `role` remains USER; `custom_roles` includes property-owner |

Use harmless sample documents for tests. KYC files must be actual readable JPG/PNG/PDF files, at most 5 MB each. Let Postman generate the multipart Content-Type.

### 4. Set up a separate approved agent

Repeat registration, verification and KYC approval for `agent.test@example.com`. Use a different account from the owner: owners cannot authorize themselves.

Submit POST `/api/v1/applications/agent/` with the agent token:

```json
{
  "experience": "Two years helping property clients.",
  "application_details": "I would like to represent property owners.",
  "country": "Nigeria",
  "state": "Lagos",
  "postal_code": "100001"
}
```

Expected: `201`. Approve using POST `/api/v1/applications/admin/agent/<application-id>/review/` with the Super Admin token and `{"decision":"APPROVED"}`. Log the agent in again, save fresh tokens and the account UUID, and confirm the active `agent` marketplace role.

### 5. Set up a scoped property moderator

The Super Admin can perform the moderation tests directly. To test delegated staff permissions, create an Admin through POST `/api/v1/auth/admins/` with the Super Admin token:

```json
{
  "first_name": "Property",
  "last_name": "Reviewer",
  "email": "property.staff.test@example.com",
  "password": "Example-Strong-Pass-123!"
}
```

Expected: `201`; save the Admin account UUID. With the Super Admin token, GET `/api/v1/auth/roles/` and find the role whose `key` is `property-manager`. Use its generated UUID (not the ACCOUNT role entries whose IDs are null).

PATCH `/api/v1/auth/users/<admin-account-id>/access-roles/`:

```json
{
  "role_ids": ["<property-manager-role-uuid>"]
}
```

Expected: `200`. This replaces the account's full custom-role list and invalidates earlier sessions. Log in afterward through POST `/api/v1/auth/admin/login/` using the staff email/password. Save the new access token as the staff token. The role grants properties.view, properties.approve, properties.reject, and properties.archive. A plain Admin without the required scopes must not gain moderation access.

### 6. Run the property Postman collection

Import [the property collection](postman/HomeLander%20Properties.postman_collection.json). Set its collection variables:

| Variable | Value |
|---|---|
| `base_url` | `http://127.0.0.1:8000` |
| `owner_access` | Fresh approved owner's access token |
| `owner_uuid` | Owner profile's `id` |
| `agent_access` | Fresh approved agent's access token |
| `agent_uuid` | Agent profile's `id` |
| `staff_access` | Scoped property moderator's access token, or Super Admin token |

Run requests individually in order. Successful requests save generated listing/photo/authorization IDs automatically. Pause at the photo upload request and select a real JPG/PNG. The collection contains intentional 404/409 requests: those status codes are expected where labelled.

The walkthrough covers public browsing, owner draft creation/editing, private photo preview, submission, staff inspection/publication, public detail/photos and price filtering, agent consent/assignment, agent creation of a rental draft, consent revocation, staff takedown, draft reopening, rejection, photo removal, and owner archival.

For each request, inspect its Description, Body, Authorization, saved response example, and Postman test result. For manual calls without the collection, use the complete property reference above.

### 7. Confirm the important access and state checks

| Test | Expected result |
|---|---|
| Public visitor guesses a private draft/pending/archived UUID or photo UUID | `404`; content remains hidden |
| Unrelated owner reads/edits/deletes another owner's listing | `404` |
| Agent creates for an owner without authorization | `403` |
| Authorized agent accesses an owner's unassigned listing | `404` |
| Owner revokes delegation | Agent loses access; existing owner records remain |
| Delegation is revoked while an agent-managed listing is pending | Approval is blocked until ownership/assignment is resolved |
| Submit without required content or a photo | `400` with field errors |
| Negative/zero price, bad currency/type, fake image, or eleventh photo | `400` |
| Submit a rental without MONTHLY/YEARLY period | `400` |
| Edit content/photos while PENDING or PUBLISHED | `409` |
| Review an already completed decision | `409` |
| Reject or staff-archive without a reason | `400` |
| Admin has view permission but lacks approve/reject/archive scope | Action returns `403` |
| Owner/creator/represented agent attempts self-review after becoming staff | `403` |
| Approved property is archived, or owner loses live eligibility | Public listing/photo requests stop resolving |
| Reopen an archived listing | DRAFT; previous reviews retained; another approval is required |

Rate limits can return `429`; wait before retrying. A `401` usually means the wrong, expired, or revoked token. Recheck which account token a request uses, especially after role assignments or password/email changes.

### 8. Recheck password recovery and session behavior

Use the account collection for the full authentication flow, or test these manually after the property walkthrough:

1. POST `/api/v1/auth/password/reset/` with `{"email":"owner.test@example.com"}`. Expect `200` with the generic reset-request message and a terminal email for an eligible account.
2. Copy that reset email's uid/token and POST `/api/v1/auth/password/reset/confirm/` with `uid`, `token`, `new_password`, and `new_password_confirm`. Expect `200`; old access and refresh tokens must fail. Do not log in between requesting and confirming the reset, since a later login invalidates the reset link.
3. Reuse the reset link: expect `400`. A verification token must not work as a password reset token or vice versa.
4. Log in using the new password. POST `/api/v1/auth/token/refresh/` with the latest refresh token; expect a replacement pair. Save the replacement refresh token; the old one must fail.
5. POST `/api/v1/auth/logout/` with the current refresh token; expect `200`, and previous account sessions must stop working.
6. Email changes through PATCH `/api/v1/auth/me/` clear email verification, send a fresh link, and invalidate sessions. Test that late in the walkthrough so it does not interrupt property setup.

### 9. Run automated checks and report findings

From an activated project terminal:

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test apps
python manage.py export_openapi --check
```

The test suite uses a separate test database. Keep normal Django password hashing enabled in development/production settings. Before committing future API changes, regenerate contracts using `python manage.py export_openapi` if the export check reports stale files.

When reporting a problem to the team, include method/path, which account role was used, the redacted request body, expected status, actual status/body, and reproducible steps. Never post access/refresh tokens, passwords, SMTP credentials, or actual identity documents into GitHub issues or collection exports.
