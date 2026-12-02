# Phase 1 — Cart + COD checkout

Status: **implemented and tested** (backend: 55 tests passing; frontend: typecheck + production build passing).

## What shipped

### Cart

- New `cart` app with `Cart` (one per customer) and `CartItem`.
- Server-calculated cart totals, tax breakdown and stock availability.
- Endpoints:
  - `GET/DELETE /cart/`
  - `POST /cart/items/`
  - `PATCH/DELETE /cart/items/<id>/`
  - `POST /cart/validate/`
- Cart requires a signed-in customer, matching the "account required" decision.
- Quantities are capped by available stock (stock minus active reservations).

### Checkout

- `POST /orders/checkout/options/` — delivery options for a saved address.
- `POST /orders/checkout/quote/` — server-authoritative totals for the selected address and delivery method.
- `POST /orders/` — creates the order, snapshots items, reserves stock, clears the cart.
- Idempotency key required; retries return the original order and never double-charge or double-reserve.
- COD is the only payment method in Phase 1; Razorpay is Phase 2.

### Delivery

- Delivery zones, pincode prefixes, fees, free-delivery thresholds and ETAs
  are managed in the `shipping` app (Django admin).
- Seeded zones: Local delivery — Kollam, Kerala, Rest of India.
- Store pickup is available from the Kollam store.
- Shipments and tracking events are managed manually for now; real carrier
  APIs are Phase 3 work. See [PHASE3.md](./PHASE3.md).

### Orders

- Customer order history, detail and cancellation.
- Admin order list/detail with search and status filters.
- Fulfillment state machine:
  `processing → packed → shipped → out_for_delivery → delivered`
  plus `cancelled`.
- Every change writes an `OrderStatusEvent`.
- Customer cancellation releases held stock.
- GST tax invoice PDF at `GET /orders/<number>/invoice/`.
- Order confirmation email plus staff new-order alert (Celery).
- Celery beat job expires stale stock reservations every 5 minutes.

### Storefront

- Global cart provider and real header cart count.
- Add-to-cart on product cards and product detail.
- `/cart` with quantity controls, stock warnings and totals.
- `/checkout` with address selection, delivery options, COD, note, totals, place order.
- `/order/confirmation/[number]`.
- `/account/orders` and `/account/orders/[number]` with timeline, cancel and invoice download.
- `/admin/orders` and `/admin/orders/[id]` with status updates and invoice download.
- `/cart`, `/checkout` and `/order/*` are protected by `proxy.ts`.

## Configuration

Add these to `tools-ecom-back/.env` in production:

```env
COD_FEE=0

STORE_NAME=Yessare Tools
STORE_ADDRESS=Chakkuvally, Kollam, Kerala 690520, India
STORE_GSTIN=
STORE_PHONE=+91 9633 968 574
STORE_EMAIL=support@yessaretools.com

EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=
EMAIL_PORT=587
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
EMAIL_USE_TLS=True
DEFAULT_FROM_EMAIL=Yessare Tools <orders@yessaretools.com>
ORDER_NOTIFICATION_EMAIL=
```

In development the default email backend is the console, so confirmation emails are printed to the server log.

Set `STORE_GSTIN` before issuing real tax invoices. Without it the PDF prints "Not configured".

## New API summary

```
GET    /cart/
DELETE /cart/
POST   /cart/items/
PATCH  /cart/items/<id>/
DELETE /cart/items/<id>/
POST   /cart/validate/

POST   /orders/checkout/options/
POST   /orders/checkout/quote/
GET    /orders/
POST   /orders/
GET    /orders/<number>/
POST   /orders/<number>/cancel/
GET    /orders/<number>/invoice/

GET    /orders/admin/
GET    /orders/admin/<id>/
PATCH  /orders/admin/<id>/status/
```

## Tests

```bash
cd tools-ecom-back
uv run python manage.py test
```

Covers cart totals and stock caps, checkout options/quote, COD order creation, idempotency, stock reservation, cancellation, invoice PDF, email notifications and admin transitions.

```bash
cd yessare-front
npm run typecheck
npm run build
```

## Deferred to later phases

- Razorpay payment capture and webhooks (Phase 2).
- Real courier rates, labels and tracking (Phase 3).
- Returns/refunds, reviews, coupons and wishlist (Phase 4).
- WhatsApp order templates (needs Meta approval).
- httpOnly customer sessions before payments go live.
- Frontend lint baseline cleanup (Phase 5).
