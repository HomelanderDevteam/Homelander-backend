# HomeLander Backend

Django + Django REST Framework + PostgreSQL, built as a **modular monolith**: one project, one database, one app per feature.

**Built so far:** authentication (email and Google), profiles, password changes, KYC submission and staff review, and a public waitlist.
**Next:** owner/agent applications, properties, verification, chat, payments, commissions, audit log.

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
| Login ID | Email | `accounts/selectors.py` |
| Phone verification (SMS code) | Not yet (needs an SMS provider) | next step |
| Token lifetimes | 30 min / 7 days | `.env` |
| Guest browsing | Every endpoint needs login unless marked public | `REST_FRAMEWORK` in `base.py` |
| Roles | No role field; roles come from approvals (KYC feature) | by design |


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
