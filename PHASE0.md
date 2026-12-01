# Phase 0 — Commerce foundation

Status: **implemented and tested** (backend: 30 tests passing; frontend: typecheck + production build passing).

## Decisions locked in

| Decision | Choice |
|---|---|
| Payments | Razorpay (integrated in Phase 2) |
| Delivery | Local delivery **and** courier |
| GST | Registered; prices are GST-inclusive by default |
| Customer login | Google Identity Services (account required) |
| Product variants | One SKU per product (no variants) |
| Product data | SKU, HSN, GST, weight and dimensions maintained per product |

## What Phase 0 added

### Backend

- **`customers` app**
  - `CustomerProfile` (Google subject, full name, phone, avatar)
  - `Address` with default-address handling and order snapshots
  - Google ID-token login → customer JWT pair
  - Customer profile and address CRUD
- **`orders` app**
  - `Order`, `OrderItem` (immutable product snapshots), `OrderStatusEvent`
  - `Payment`, `StockReservation`, `StockMovement`
  - Transaction-safe order creation service with idempotency keys
  - Stock reservation → commit on payment → release/restock on cancellation
  - Customer order list/detail/cancel APIs
- **Catalog hardening**
  - Product: `sku`, `slug`, `hsn_code`, `gst_rate`, `price_includes_tax`, weight/dimensions, `is_active`, `low_stock_threshold`
  - Category and Brand: `slug`, `is_active`
  - Product images: `alt_text`, `position`, `is_primary`
  - Storefront queries filter to active products/sections; staff can request inactive rows
  - Product image processing now runs on the single-image admin upload too
- **Auth separation**
  - `/auth/login/` is staff-only
  - Customer login is `/customer/auth/google/`
  - Customer tokens carry `role=customer` and `is_staff=false`
  - `get_role()` reads roles from the database (no stale reverse-relation cache)
  - Scoped throttles on staff/customer login endpoints
- **Fixes**
  - Broken `product/tests.py` replaced with real tests
  - Dry-run bulk import no longer caches rolled-back brands
  - Bulk import template includes commerce columns
  - WhatsApp webhook verifies `X-Hub-Signature-256`
  - `catalogure` and iBell importer no longer hardcode `/home/das`
  - `.env.example` added (both apps)
  - CI workflows added

### Frontend

- Customer auth client (`lib/customerAuth.ts`) with token refresh
- Google sign-in button and `/account/login`
- `/account` landing page
- `/account/addresses` address book (list, add, delete, set default)
- `proxy.ts` now protects `/account/*` separately from `/admin/*`
- Search page fixed for Next 16 `searchParams` Promise + query encoding
- Header search now actually submits to `/search`
- `ProductCard` accepts both image strings and image arrays (fixes `/product` crash)
- Admin product list can include inactive products; no hardcoded `localhost`
- Admin brand/product selectors include inactive brands
- Privacy/data-deletion placeholder identity corrected

## New API endpoints

```
POST /customer/auth/google/
POST /customer/auth/refresh/
GET  /customer/me/
PATCH /customer/me/update/
GET/POST /customer/addresses/
GET/PATCH/DELETE /customer/addresses/<id>/
POST /customer/addresses/<id>/default/
GET  /orders/
GET  /orders/<number>/
POST /orders/<number>/cancel/
```

Order creation is currently a service (`orders.services.create_order`) used by tests; the checkout endpoint is Phase 1.

## Setup

1. Create a Google OAuth **Web** client in Google Cloud Console.
2. Add the same client id to both env files:

```bash
# tools-ecom-back/.env
GOOGLE_OAUTH_CLIENT_ID=xxxx.apps.googleusercontent.com

# yessare-front/.env.local
NEXT_PUBLIC_GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

3. Run migrations:

```bash
cd tools-ecom-back
uv sync
uv run python manage.py migrate
uv run python manage.py runserver
```

4. Frontend:

```bash
cd yessare-front
npm ci
npm run dev
```

### Google OAuth Web client

1. Google Cloud Console → **Google Auth Platform → Clients → Create client**.
2. Application type: **Web application**.
3. Authorized JavaScript origins (no trailing slash, no path):
   - `http://localhost:3000`
   - `http://127.0.0.1:3000`
   - `https://yessaretools.com`
   - `https://www.yessaretools.com`
   - add the staging origin if used
4. Authorized redirect URIs: **none** — the storefront uses the Google
   Identity Services ID-token flow, not an authorization-code redirect.
5. Put the client ID in both env files:
   - backend: `GOOGLE_OAUTH_CLIENT_ID`
   - frontend: `NEXT_PUBLIC_GOOGLE_CLIENT_ID`
6. The **client secret is not used** by this flow. Never add it to the
   frontend or commit it; store it only in backend secrets if a future
   server-side OAuth flow needs it.
7. In **Audience**, either publish the app or add the Google accounts that
   will sign in as test users.

## Tests

```bash
# Backend (needs Postgres; see .env.example)
cd tools-ecom-back
uv run python manage.py test

# Frontend
cd yessare-front
npm run typecheck
npm run build
```

## Interim compromises (fix before launch)

1. Customer tokens are in JS-readable cookies, like the existing panel. Move to httpOnly cookies via a Next route handler/BFF before payments go live.
2. `is_in_stock` currently reflects `Product.stock`, not `stock - held reservations`. Add an available-stock field when the storefront cart is built.
3. GST invoice numbering, shipping rates, coupons, reviews, returns and Razorpay are later phases.
4. Frontend lint has a pre-existing error baseline; CI runs typecheck until the Phase 5 cleanup.

## Phase 1 next

Cart + checkout with COD:

1. `cart` app: cart, cart items, guest/anonymous token storage, merge on login.
2. Checkout API: validate address, stock, totals; call `create_order`.
3. Customer checkout UI and order confirmation.
4. Admin order queue (list/detail/status updates).
5. Order confirmation email/WhatsApp and GST invoice PDF.
