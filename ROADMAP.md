# Yessare Commerce Roadmap

Goal: turn the current product catalog into a complete e-commerce platform with customer accounts, cart, checkout, online payments, delivery, order management, returns and reviews.

This document is the shared plan for both repositories:

- `yessare-front` — storefront + admin panel (Next.js)
- `tools-ecom-back` — API (Django + DRF, Celery, Postgres, Redis)

Phase 0 is complete. See [PHASE0.md](./PHASE0.md) for what shipped.

---

## Locked decisions

| Area | Decision |
|---|---|
| Payments | Razorpay (cards, UPI, netbanking, wallets). Integration starts in Phase 2. |
| Cash on delivery | Supported from Phase 1. |
| Delivery | Both local delivery (own fleet) and courier. |
| GST | Registered business; prices are GST-inclusive by default, with per-product HSN and rate. |
| Customer login | Google Identity Services only. |
| Checkout | Account required. Guests may build a cart, but must sign in before checkout. |
| Product variants | One SKU per product. No size/voltage/kit variants in v1. |
| Product data | SKU, HSN, GST rate, weight and dimensions are maintained per product. |
| Currency | INR only. |
| Architecture | Modular Django monolith + Next.js storefront/admin. No microservices. |

---

## Current state — Phase 0 (done)

- Separate staff and customer auth. Customers sign in with Google; staff use the admin login.
- Customer profile and address book.
- Catalog hardened with SKU, slug, HSN, GST, weight, dimensions, active flags and low-stock thresholds.
- Order, order item snapshots, status events, payment records, stock reservations and stock ledger.
- Transaction-safe, idempotent order creation service with stock hold/commit/release.
- Customer order list/detail/cancel APIs.
- Inactive catalog filtering, bulk-import template updates, image-processing fix, WhatsApp webhook signatures.
- Backend test suite (30 tests) and CI; frontend typecheck + production build.

Not yet built: cart, checkout endpoint/UI, Razorpay, shipping rates, notifications, returns, reviews, coupons, wishlist, analytics.

---

## Architecture principles

1. **Server is authoritative.** Prices, discounts, taxes, shipping and stock are calculated on the server. Never trust a client-supplied amount.
2. **Orders are immutable records.** `OrderItem` stores name, SKU, price, tax and image snapshots so later product edits never rewrite history.
3. **Money uses `Decimal`.** No floats. Store INR with two decimal places.
4. **Stock is transactional.** Hold on order creation, commit on payment, release on expiry/cancel, restock on cancellation/return. Every change writes a stock ledger row.
5. **Idempotency everywhere money moves.** Checkout and payment webhooks must tolerate retries without duplicate orders or duplicate captures.
6. **Async work stays async.** Images, imports, notification delivery and reservation expiry run through Celery.
7. **Two auth realms.** A customer token can never satisfy the admin gate; a staff token is not a customer session.
8. **GST is explicit.** Each product declares HSN, rate and whether its price includes tax. Invoice numbering is sequential and legal.

---

## Phase 1 — Cart + COD checkout (implemented)

Status: **implemented**. See [PHASE1.md](./PHASE1.md) for setup, endpoints and known interim behaviour.

### Backend

- New `cart` app:
  - `Cart` and `CartItem` models.
  - Anonymous cart token (signed cookie) while browsing; merge into the customer cart on login.
  - Server-calculated line totals, subtotal and tax summary.
  - Stock validation on add/update and again at checkout.
  - Cart endpoints:
    - `GET /cart/`
    - `POST /cart/items/`
    - `PATCH /cart/items/<id>/`
    - `DELETE /cart/items/<id>/`
    - `POST /cart/merge/`
    - `POST /cart/validate/`
- Checkout:
  - `POST /checkout/quote/` — address, pincode, delivery method, cart → stock check, totals, ETA.
  - `POST /orders/` — validated checkout payload + idempotency key → `orders.services.create_order`.
  - Reject inactive products, missing prices or insufficient stock.
- Order lifecycle:
  - COD order status `processing`, payment status `cod_pending`.
  - Customer cancellation releases held stock.
  - Staff status transitions: processing → packed → shipped → out for delivery → delivered.
- Admin:
  - Order list with status/payment/date filters.
  - Order detail with items, address, totals, status timeline and internal notes.
  - Status update action and packing slip.
- Notifications:
  - Order confirmation email and WhatsApp message.
  - New-order alert to staff.
  - GST invoice PDF with sequential invoice number.
- Reservation expiry job (Celery beat or cron).

### Frontend

- Global cart state synced with the API; mini-cart drawer and real header badge.
- `/cart` page with quantity controls, stock warnings and totals.
- `/checkout`:
  - Address selection or new address.
  - Delivery method and pincode check.
  - Order summary, COD selection, place order.
  - Idempotency key generated per checkout attempt.
- `/order/confirmation/[number]`.
- `/account/orders` and `/account/orders/[id]` with status timeline and cancel action.
- Admin `/admin/orders` and `/admin/orders/[id]`.
- Resolve the current `/cart` dead link and wire all "Add to cart" buttons.

### Definition of done

A signed-in customer can add products, see accurate stock and totals, checkout with COD, receive a confirmation, and see the order in their account. Staff can see and move the order through fulfillment.

---

## Phase 2 — Razorpay payments

Target: roughly 2–3 developer-weeks.

### Backend

- Razorpay order creation for an existing Yessare order.
- Razorpay Checkout integration on the frontend.
- Server-side signature verification for the browser callback.
- Webhook endpoint with:
  - `X-Razorpay-Signature` verification.
  - Event idempotency (unique gateway event/payment ids).
  - Handling for `payment.captured`, `payment.failed`, `refund.processed`.
- Payment state machine:
  - `pending → authorized → captured`
  - `failed`, `refunded`, `partially_refunded`.
- Commit stock only after capture; expire unpaid orders and release holds.
- Full and partial refunds, refund status sync, admin notes.
- Reconciliation report: order total vs captured vs refunded.
- Admin payment detail and retry/pay-again flow for failed payments.

### Frontend

- Payment method selector: UPI/card/netbanking via Razorpay + COD.
- Razorpay modal, success/failure handling, retry.
- Payment pending/failed states in account and admin.
- Never handle or store card data.

### Definition of done

A customer can pay online, the order is confirmed only after a verified webhook, refunds work, and finance can reconcile payments against orders.

---

## Phase 3 — Delivery at scale (partially implemented)

Status: **Phase 3.1 implemented** — delivery zones, pincode serviceability and manual shipment tracking. Carrier API integration is pending credentials. See [PHASE3.md](./PHASE3.md).

### Backend

- `DeliveryZone` / pincode serviceability.
- Rate rules by zone, weight, order value and delivery method.
- `Shipment` and `ShipmentEvent` models.
- Local delivery:
  - Zone-based fee and ETA.
  - Delivery slot selection.
  - Driver assignment (simple admin workflow).
- Courier:
  - Shiprocket or Delhivery integration.
  - Rate quote, label, AWB, pickup request.
  - Tracking webhook/polling.
  - NDR and RTO handling.
- Store pickup option.
- Weight and dimension validation before quoting.

### Frontend

- Pincode checker on product and cart pages.
- Delivery options and ETA at checkout.
- Tracking timeline in customer account and admin.
- Shipping notifications (email/WhatsApp/SMS).

### Definition of done

Serviceable pincodes are enforced, delivery fees are calculated from real weights, shipments get AWB/tracking, and customers can follow delivery status.

---

## Phase 4 — Customer experience (partially implemented)

Status: **Phase 4.1 implemented** — coupons, wishlist, verified reviews and returns/refunds. Abandoned-cart recovery and profile editing UI are deferred. See [PHASE4.md](./PHASE4.md).

- Account area completion: profile edit, order history, tracking, returns, saved addresses (address book already shipped).
- Wishlist for signed-in customers; guest wishlist merged on login.
- Reviews:
  - Verified-purchase reviews tied to order items.
  - Ratings, moderation, images.
  - Aggregate rating on product pages and JSON-LD.
- Coupons:
  - Percentage/flat, min order, max discount.
  - Product/category/brand applicability.
  - Per-user and total usage limits, validity window, first-order-only, COD exclusion.
- Returns and refunds:
  - Return request per order item with reason and photos.
  - Approval, pickup, restock, refund to source or bank details for COD.
  - Credit note for GST.
- Abandoned-cart recovery.
- Order cancellation rules and partial cancellations.

### Definition of done

Customers can manage their account, save products, review purchases, apply coupons, request returns, and track refunds without contacting support.

---

## Phase 5 — Growth and hardening

Target: roughly 2–3 developer-weeks.

### SEO and marketing

- Product/category/brand slugs in URLs (schema already supports slugs).
- Per-page metadata, OpenGraph, canonical URLs.
- `Product`, `Offer`, `BreadcrumbList` and `Review` JSON-LD.
- `sitemap.xml`, `robots.txt`, Google Merchant Center feed.
- GA4, Meta Pixel + Conversions API, server-side purchase events.
- Cookie consent and privacy controls.
- Abandoned-cart and win-back campaigns.

### Performance and reliability

- Cache homepage sections and catalog queries in Redis.
- Remove N+1 queries; add `prefetch_related`/`select_related` where needed.
- Consistent `next/image` usage and responsive image sizes.
- Search filters, sorting, facets and pagination.
- Load test checkout and payment webhooks.
- Sentry, structured logs, health checks, backups, staging environment.

### Security and compliance

- Move customer sessions behind a Next BFF with httpOnly, Secure, SameSite cookies.
- Rotate and store secrets outside the repo.
- Add CSRF protection where cookie-based auth is used.
- Audit log for admin actions.
- Rate limiting and bot protection on auth, checkout and coupon endpoints.
- DPDP Act: consent, data export/deletion, retention policy.
- Publish real Terms, Shipping, Returns/Refunds, Cancellation and Privacy policies.
- GST invoice series, credit notes and e-invoicing readiness.
- Resolve the frontend lint baseline and re-enable lint in CI.

### Definition of done

The store is measurable, indexable, secure enough for real payments, observable in production, and legally documented.

---

## Cross-cutting workstreams

### Notifications

- Email provider: SES or Resend.
- SMS: MSG91/Twilio; India requires DLT registration for transactional SMS.
- WhatsApp Cloud API: business-initiated messages require pre-approved Meta templates. Start approval early.
- Events: OTP, order placed, paid, packed, shipped, delivered, cancelled, refunded, abandoned cart, low stock.

### GST and invoicing

- HSN and GST rate per product (fields shipped in Phase 0).
- Decide inclusive vs exclusive pricing per product.
- Sequential invoice numbers, seller GSTIN, buyer details, tax breakup.
- Credit notes for returns.
- E-invoicing if turnover crosses the Indian threshold.

### Data readiness

This is the largest non-code risk:

- SKU for every product.
- HSN code and GST rate for every product.
- Weight and package dimensions for every product.
- Accurate stock.
- Category and brand assignment.
- Product images and alt text.

### Testing and CI

- Backend: Django/DRF tests for every service and endpoint; payment webhook fixtures; stock concurrency tests.
- Frontend: Playwright checkout E2E; API contract tests.
- CI: backend tests, frontend typecheck/build, lint once cleaned.

### Admin roles

Start with `admin` and `viewer`. Add fulfillment/support roles only when order volume requires it.

---

## Out of scope for v1

- Multi-vendor marketplace.
- Subscriptions or rentals.
- International shipping and multi-currency.
- Product variants (size/voltage/kit).
- Loyalty points, referrals and wallet.
- Native mobile app.
- Advanced warehouse management.

---

## Timeline summary

| Phase | Scope | Estimate |
|---|---|---|
| 0 | Foundation (done) | 2–3 weeks |
| 1 | Cart + COD checkout | 3–4 weeks |
| 2 | Razorpay payments | 2–3 weeks |
| 3 | Delivery and tracking | 2–3 weeks |
| 4 | Accounts, reviews, coupons, returns | 3–4 weeks |
| 5 | SEO, analytics, hardening, compliance | 2–3 weeks |

Total to a credible v1: roughly 14–20 developer-weeks, plus product-data cleanup, GST setup, policy writing, WhatsApp template approval and DLT registration.

---

## Main risks

1. **Product data gaps.** Shipping and GST cannot be correct without weights, dimensions, HSN codes and SKUs.
2. **Payment webhook reliability.** Webhooks must be idempotent, verified and monitored; the browser callback alone is not proof of payment.
3. **Inventory concurrency.** Reservations must be atomic and expiry must run reliably.
4. **Notification lead times.** WhatsApp template approval and SMS DLT registration are outside engineering control.
5. **Interim token storage.** Customer tokens are currently JS-readable; move to httpOnly before real payments.
6. **Scope creep.** Variants, marketplace features and loyalty should stay out of v1.

---

## Definition of done for v1

A customer can sign in with Google, browse accurate stock, add to cart, check out with COD or Razorpay, receive confirmation and invoices, track delivery, and request a return. Staff can manage products, orders, fulfillment, payments and refunds from the admin panel. The system is tested, monitored, backed up, and legally documented.
