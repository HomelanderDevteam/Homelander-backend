# Shareable HomeLander Swagger / OpenAPI

This contract covers authentication, email resend/verification, password recovery, profiles and sessions, account administration, roles/permissions, audits, private KYC and reviews, agent/owner applications, property listings/consent/photos/moderation, and waitlist. Django admin HTML screens are not REST endpoints and are outside this contract.

## Open the interactive documentation

Start the local server:

```powershell
python manage.py migrate
python manage.py runserver
```

- Swagger UI: http://127.0.0.1:8000/api/docs/
- ReDoc: http://127.0.0.1:8000/api/redoc/
- Live YAML schema: http://127.0.0.1:8000/api/schema/
- Live JSON schema: http://127.0.0.1:8000/api/schema/?format=json

The live contract is generated from the actual routes and serializers. The example request bodies use dummy credentials, sample addresses, and replaceable UUID/token values. Schema generation does not export database records or configured credentials.

## Share with the team

- Send `docs/openapi.yaml` or `docs/openapi.json`. Teammates can import either into Postman or an OpenAPI-compatible Swagger viewer/editor to see request bodies, response schemas, examples, errors, uploads, and authorization requirements.
- Once deployed, share `https://<your-api-host>/api/docs/` for live interactive Swagger and `/api/schema/` for its current contract. Replace the placeholder with your actual API host.
- `127.0.0.1` points to the computer of the person opening the URL. Your local Swagger link does not expose your computer's server to remote teammates. They need their own local checkout/server, an agreed LAN/tunnel address, or the deployed API.
- Checked-in exports target `http://127.0.0.1:8000`. Change the imported file's server to the API you intend to call, or regenerate with `--server` below. The hosted Swagger page uses the host on which it is opened.
- For manual requests and expected outcomes, also see [the property endpoint guide](../apps/properties/README.md) and the JSON collections under `postman/`.

## Authenticate and try requests

**Postman/native clients:** log in without an `Origin` header and without leftover auth cookies. Copy the returned access token. In Swagger select **Authorize → bearerAuth**, paste the token only, and authorize. Do not paste a refresh token or include the `Bearer ` prefix. Protected requests use the account's actual permissions; documenting an endpoint never grants access to it.

**Same-origin Swagger/browser sessions:** first execute GET `/api/v1/auth/csrf/`. Browser login can set HttpOnly cookies and return only the profile. The hosted Swagger template supplies same-origin CSRF handling on unsafe requests. Raw browser clients must retain the CSRF cookie and send `X-CSRFToken`; HttpOnly authentication cookies are browser-managed, not manually entered in Swagger. Custom frontends on other origins also require configured CORS/CSRF trusted origins and credentialed requests.

Register and verify email before normal-user login. Local emails print in the server terminal. KYC precedes owner/agent applications; approval awards marketplace roles. Property publication requires an eligible owner, complete content/photos, and a separate scoped moderator. UUID URL parameters are database `id` values, not public IDs such as `HML-USR-000001`. Roles/password/email changes and new marketplace grants can revoke sessions: log in again instead of reusing invalid tokens.

## Regenerate before pushing API changes

```powershell
python manage.py export_openapi
python manage.py export_openapi --check
```

The command validates the complete contract and writes both formats. `--check` writes nothing and fails if the files have become stale. Regenerate whenever routes, serializers, annotations, or documented examples change.

For a deployed API origin:

```powershell
python manage.py export_openapi --server https://api.example.com
```

Use your actual API origin without `/api/v1`, credentials, or a query string. Do not put passwords or access tokens into shared contracts. The YAML and JSON are ready to commit alongside the backend changes; existing `.env`, database files, backups, and private uploads remain excluded by Git.
