# Property listings API

Local base URL: `http://127.0.0.1:8000/api/v1/properties/`.
Run `python manage.py migrate` and `python manage.py runserver` first. Swagger is at `/api/docs/`.

## Accounts and workflow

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

## Content and common responses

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

## Every endpoint

### 1. GET `/` — public browsing

No body or login. Returns `200` with paginated public listings. Filters: `listing_type`, `property_type`, `currency`, `city`, `state`, `country`, `min_price`, `max_price`, `min_bedrooms`, `search`, and `ordering=newest|price|-price`. Select a currency for any price filter or price ordering, so NGN and USD are not compared as equivalent amounts.

Example: `?listing_type=SALE&city=Lagos&currency=NGN&max_price=30000000&ordering=price`. Invalid enum/numeric/range filters return `400`.

### 2. GET `/<listing-uuid>/` — public detail

No body or login. Returns `200` with the public listing, or `404` for drafts, pending, rejected, archived, ineligible-owner, or nonexistent listings. Knowing a draft UUID does not reveal it.

### 3. GET `/my/` — managed listings

Owner/agent token, no body. Returns `200` with paginated private listings. Owners see their own records, including archived ones. Agents see only assigned listings with valid current authorization/eligibility. Optional `?status=DRAFT` or another valid state.

### 4. POST `/my/` — create a draft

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

### 5. GET `/my/<listing-uuid>/` — private detail

Owner or currently authorized assigned agent token, no body. Returns `200` with private content and moderation history. Unrelated or revoked agents receive `404`.

### 6. PATCH `/my/<listing-uuid>/` — content edit

Owner/authorized assigned agent token. Example body: `{"price":"26000000.00","description":"Updated description."}`. Returns `200` with private data. Only `DRAFT`/`REJECTED` are editable; other states return `409`. Ownership/assignment changes through this route return `400`.

### 7. DELETE `/my/<listing-uuid>/` — archive

Owner/authorized assigned agent token, no body. Returns `204` with no body. The listing disappears from public browsing and its public photo routes immediately. Repeating archival is safe. This does not permanently delete evidence/history.

### 8. POST `/my/<listing-uuid>/reopen/` — reopen for editing

Owner/authorized assigned agent token, no body. Returns `200` with `status:"DRAFT"` and cleared publication/review timestamps. Only `ARCHIVED` can be reopened; otherwise `409`. Previous review records remain. Reopening does not republish anything.

### 9. POST `/my/<listing-uuid>/submit/` — submit for review

Owner/authorized assigned agent token, no body. Returns `200` with `status:"PENDING"` and `submitted_at`. Requires complete description/location, positive price, correct rent period, and at least one photo. Missing content returns field errors with `400`. Content and photos are frozen while pending.

### 10. GET `/authorizations/` — inspect consent records

Authenticated, verified account token, no body. Returns `200` with paginated outgoing/incoming authorization records. Each has `id`, `owner_id`, `agent_id`, `is_active`, `created_at`, and `updated_at`. Revoked records remain visible to their parties.

### 11. POST `/authorizations/` — grant consent

Owner token, body: `{"agent_id":"<agent-uuid>"}`. Returns `200` with the active authorization. Owner and agent must both have the relevant active marketplace role and approved KYC. Agents cannot authorize themselves. Regranting uses the existing authorization ID and sets it active.

### 12. DELETE `/authorizations/<authorization-uuid>/` — revoke consent

The granting owner's token, no body. Returns `204`. Agents lose management/photo-preview access through this authorization. Owners keep their property records, and existing published content remains under the owner's control. Other users cannot revoke the record (`404`).

### 13. POST `/my/<listing-uuid>/agent/` — assign/remove an agent

Owner token, body: `{"agent_id":"<authorized-agent-uuid>"}` or `{"agent_id":null}`. Returns `200` with the updated listing. Assignment can change without editing published content. Agents cannot reassign themselves or transfer ownership. Consent must already exist for a non-null agent.

### 14. POST `/my/<listing-uuid>/photos/` — upload a photo

Owner/authorized assigned agent token. Postman Body > form-data: `image` as File and optional `caption` as Text. Let Postman generate multipart Content-Type. Use an actual readable JPG/PNG, at most 5 MB and 20 megapixels. Up to ten photos per listing; draft/rejected only. Images are resized to fit 2400x2400, stripped of metadata, and stored as JPEG.

Returns `201`: `{"id":"<photo-uuid>","caption":"Living room","url":"<private-preview-api-url>"}`. Fake files, oversized images, unsupported formats, and an eleventh photo return `400`. Rate limit is 30 uploads per hour per user.

### 15. DELETE `/my/<listing-uuid>/photos/<photo-uuid>/` — remove a photo

Owner/authorized assigned agent token, no body. Returns `204`; bytes are removed after database commit. Draft/rejected only (`409` otherwise). A photo must belong to the specified listing.

### 16. GET `/my/<listing-uuid>/photos/<photo-uuid>/file/` — private photo preview

Owner/authorized assigned agent token, no body. Returns `200 image/jpeg`. Unknown/unmanaged listing/photo pairs return `404`. Private URLs never expose KYC files or raw storage locations.

### 17. GET `/media/<photo-uuid>/` — public photo

No body or login. Returns `200 image/jpeg` only while the associated listing is public; otherwise `404`. Responses use `Cache-Control: private, no-store` to avoid shared caches serving photos after removal. Public listing JSON uses this route.

### 18. GET `/staff/` — moderation queue

Super Admin or active verified Admin with `properties.view`; no body. Returns `200` with paginated private listings, defaulting to `PENDING`. Use `?status=PUBLISHED`, `REJECTED`, `DRAFT`, or `ARCHIVED` to inspect another state.

### 19. GET `/staff/<listing-uuid>/` — inspect for moderation

Same viewing permission, no body. Returns `200` with private content, owner/agent IDs, and review history. Photo links use staff preview routes. No moderation access is inferred from `is_staff` alone.

### 20. GET `/staff/<listing-uuid>/photos/<photo-uuid>/file/` — moderation photo

Requires `properties.view` (or Super Admin), no body. Returns `200 image/jpeg` for an exact listing/photo match, even before publication. Does not grant write access.

### 21. POST `/staff/<listing-uuid>/review/` — approve/reject

Requires `properties.view` and the decision-specific scope: `properties.approve` or `properties.reject` (Super Admin has both). Body: `{"decision":"APPROVED"}` or `{"decision":"REJECTED","reason":"Correct the price and description."}`.

Returns `200` with `status:"PUBLISHED"` or `"REJECTED"`. Approval rechecks owner eligibility and content readiness. Rejection requires a reason (`400` otherwise). Only `PENDING` can be reviewed (`409` otherwise). Owners, creators, and represented agents cannot review their own listings even after becoming staff. Every decision records review history and a security audit event.

### 22. POST `/staff/<listing-uuid>/archive/` — staff takedown

Requires `properties.view` and `properties.archive` (or Super Admin). Body: `{"reason":"Listing information is misleading."}`. Returns `200` with `status:"ARCHIVED"` and a recorded archive reason. History is retained and the public listing/photos stop resolving.

## Recommended test order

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
