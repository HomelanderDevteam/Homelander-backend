# HomeLander Backend

Django + Django REST Framework + PostgreSQL, built as a **modular monolith**: one project, one database, one app per feature.

**Built so far:** role-based authentication, email verification/password reset, and waitlist.
**Next:** KYC, owner/agent applications, properties, verification, chat, payments, commissions, audit log.

---

## 1. Run it on your computer

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
python manage.py migrate
python manage.py ensure_superuser    # requires ADMIN_EMAIL and ADMIN_PASSWORD in .env
python manage.py runserver 0.0.0.0:8000
```

- API docs for the frontend (Swagger, try requests in the browser): http://localhost:8000/api/docs/
- Staff admin: http://localhost:8000/admin/  (log in with the phone number or email)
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
        ├── selectors.py      read-only queries ("find a user by phone or email")
        ├── services.py       the business actions (register_user, login_user, ...)
        ├── serializers.py    check incoming data, shape outgoing data
        ├── views.py          thin: receive request, call service, return response
        ├── urls.py           the feature's web addresses
        ├── admin.py          staff admin screens
        ├── backends.py       lets Django log in with phone OR email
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

## 3. Authentication API

Base path: `/api/v1/auth/`. Browser clients use HttpOnly `hl_access` and `hl_refresh` cookies;
unsafe browser requests must send the CSRF token from `GET /csrf/` in `X-CSRFToken`. The frontend
mutator handles both automatically. Non-browser clients can continue using bearer access tokens
and JSON refresh tokens. Browser API responses do not expose tokens to JavaScript.

| Method | Path | Access |
|---|---|---|
| POST | `register/` | Public USER registration; sends verification email |
| POST | `login/` | Any role; role is determined by the authenticated account |
| POST | `admin/login/` | ADMIN only; retained for role-specific clients |
| POST | `super-admin/login/` | SUPER_ADMIN only; retained for role-specific clients |
| POST | `email/verify/` | Public; consumes emailed `uid` and `token` |
| POST | `password/reset/request/` | Public; does not reveal whether an email exists |
| POST | `password/reset/` | Public; consumes emailed `uid` and `token` |
| POST | `token/refresh/` | Refresh cookie or native refresh token |
| POST | `logout/` | Invalidates refresh and access sessions |
| GET/PATCH | `me/` | Authenticated account |
| POST | `password/change/` | Authenticated account |
| GET/POST | `admins/` | SUPER_ADMIN only |
| PATCH/DELETE | `admins/{uuid}/` | SUPER_ADMIN only; DELETE deactivates |
| GET/POST | `roles/` | SUPER_ADMIN only; list role/permission catalog or create a role |
| GET/PATCH/DELETE | `roles/{uuid}/` | SUPER_ADMIN only; update or remove an unassigned custom role |
| GET | `permissions/` | SUPER_ADMIN only; list permissions and their availability |
| GET | `users/` | ADMIN or SUPER_ADMIN |
| PATCH | `users/{uuid}/` | ADMIN or SUPER_ADMIN; account activation only |
| PATCH | `users/{uuid}/role/` | SUPER_ADMIN only; promotes a USER to ADMIN or SUPER_ADMIN |
| GET/PATCH | `users/{uuid}/access-roles/` | SUPER_ADMIN only; view or replace roles on USER or ADMIN accounts |
| DELETE | `users/{uuid}/access-roles/{role_uuid}/` | SUPER_ADMIN only; revoke one role assignment |
| GET | `role-assignments/history/` | SUPER_ADMIN only; recent assignment and revocation history |
| GET/POST | `super-admins/` | SUPER_ADMIN only; list or create Super Admin accounts |
| GET | `audit/` | SUPER_ADMIN only |

`USER`, `ADMIN`, and `SUPER_ADMIN` are assigned by backend policy. Public registration ignores
privileged fields. Human-readable IDs are generated by the backend (`HML-USR-000001`,
`HML-ADM-000001`, `HML-SAD-000001`); the UUID remains the database primary key. Migration `0005`
preserves current accounts and backfills their IDs and roles from existing staff flags.
`USER`, `ADMIN`, and `SUPER_ADMIN` remain the authentication/account roles stored on each user.
The role catalog also seeds six marketplace role definitions and 16 operational role definitions
(the other two operational roles, `ADMIN` and `SUPER_ADMIN`, are the protected account roles).
System role definitions cannot be edited or deleted. Marketplace roles may be assigned only to
normal user accounts; operational roles may be assigned only to Admin accounts. Public registration
does not accept role assignments, and no ownership, agent, or verification privileges are granted
automatically. Assigning an operational role to an Admin account suppresses that account's legacy
user-management defaults; the account receives only the explicitly assigned active permissions.

Permissions are stored in the `AccountPermission` table and related to roles through a database
many-to-many relation. Existing custom-role JSON permissions are copied by migration `0008`; the
idempotent catalog migration `0009` seeds the permission catalog and protected role definitions
without overwriting existing roles. Custom roles begin with no permissions. Only `users.view` and
`users.manage_status` are currently active and assignable, because those are the only custom-role
permissions enforced by existing staff APIs. Other marketplace and operational permissions are
present but inactive until corresponding backend endpoints and authorization checks are built.
Admin-account management, role management, and audit access remain reserved for built-in
`SUPER_ADMIN`. Role changes revoke affected sessions and are recorded in the security audit log;
role assignment changes are also retained in the append-only assignment history endpoint.

The backend currently implements authentication/account APIs and waitlist APIs, not property,
agent, enquiry, transaction, or finance APIs. The seeded marketplace/operational role definitions
therefore describe the planned role taxonomy only; they do not enable access to those unimplemented
features.

Registration requires an email verification link before login. Password reset and verification
links are sent by Django email. Local development defaults to the console email backend; production
requires SMTP environment variables. Set `FRONTEND_BASE_URL` to the frontend origin. For a
cross-site frontend/API deployment, set `AUTH_COOKIE_SAMESITE=None`, `AUTH_COOKIE_SECURE=True`,
and configure exact `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` values.

Use the controlled `python manage.py ensure_superuser` bootstrap command only for the initial
Super Admin. It requires `ADMIN_EMAIL` and a policy-compliant `ADMIN_PASSWORD`; it does not promote
an existing lower-privilege account. Later admin accounts are managed through the authenticated
Super Admin API/dashboard.

---

## 4. Put it online for development

**Fastest (no deploy):** run `python manage.py runserver 0.0.0.0:8000` and share it through a tunnel such as ngrok (`ngrok http 8000`) or a Cloudflare quick tunnel. The URL works until you stop the tunnel.

**Stable URL: Render** (free web service, cold starts after inactivity, free database is time-limited; check render.com for current limits):
1. Push this folder to a GitHub repository.
2. Render dashboard -> New -> Blueprint -> choose the repo (it reads `render.yaml`).
3. Configure `ADMIN_EMAIL`, `ADMIN_PASSWORD`, SMTP settings, `FRONTEND_BASE_URL`, and exact CORS/CSRF
   origins in the Render dashboard. The start command creates the initial Super Admin if configured.
4. Open `https://<your-service>.onrender.com/api/docs/`.

Other hosts (Railway, Fly.io, a VPS) work too: set `DJANGO_SETTINGS_MODULE=config.settings.prod`, `SECRET_KEY`, `DATABASE_URL`, and use the `Procfile` command.

---

## 5. Decisions made for tonight (change them in one place)

| Decision | Chosen for now | Where to change |
|---|---|---|
| Login ID | Email, phone number, or generated HomeLander User ID | `accounts/services.py` |
| Roles | USER, ADMIN, SUPER_ADMIN; persisted on the user | `accounts/models.py` |
| Browser session | HttpOnly JWT cookies with CSRF protection | `accounts/auth_cookies.py`, `accounts/authentication.py` |
| Email delivery | SMTP via environment variables; local console backend | `config/settings/base.py` |
| Token lifetimes | 30 min / 7 days | `.env` |
| Guest browsing | Every endpoint needs login unless marked public | `REST_FRAMEWORK` in `base.py` |
