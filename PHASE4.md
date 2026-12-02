# Phase 4 — Customer experience

Status: **Phase 4.1 implemented and tested** (backend: 92 tests passing; frontend: typecheck + build passing).

## What shipped

### Coupons

- New `promotions` app with `Coupon` and `CouponRedemption`.
- Percentage or fixed discounts, optional maximum discount.
- Minimum order amount, validity window, total usage limit and per-customer limit.
- First-order-only coupons.
- Optional COD exclusion.
- Scope by products, categories or brands; empty scope applies to the whole cart.
- `POST /coupons/validate/` for checkout preview.
- Checkout quote and order creation accept `coupon_code`.
- Order records `coupon_code` and `discount_total`; redemption is written once even when checkout is retried.
- Coupon usage limit is re-checked under a database lock at redemption time.
- Admin: Django admin for coupons and redemptions.

### Wishlist

- New `wishlist` app with `WishlistItem`.
- Endpoints:
  - `GET /wishlist/`
  - `POST /wishlist/toggle/`
  - `DELETE /wishlist/items/<id>/`
- Product-page heart button and `/account/wishlist`.

### Reviews

- New `reviews` app with `Review`.
- Public approved-review list with average rating:
  - `GET /reviews/products/<id>/`
- Customer eligibility:
  - `GET /reviews/products/<id>/eligibility/`
- Verified-purchase review submission:
  - `POST /reviews/products/<id>/create/`
  - Requires a delivered order containing the product.
  - One review per customer per product.
  - Reviews are created pending moderation.
- Product page shows the rating summary, approved reviews and review form.
- Admin: Django admin actions to approve/unapprove reviews.

### Returns and refunds

- `ReturnRequest` and `ReturnItem` models on the order domain.
- Customer can request a return within `RETURN_WINDOW_DAYS` (default 7) after delivery.
- Quantities cannot exceed purchased quantity minus previous returns.
- One active return per order.
- Endpoints:
  - `GET/POST /orders/<number>/returns/`
  - `GET /orders/admin/returns/`
  - `GET/PATCH /orders/admin/returns/<id>/`
- Customer order page shows return status and a return request form.
- Admin `/admin/returns` list and detail screens.
- Return statuses:
  `requested → approved → pickup_scheduled → received → refunded`
  plus `rejected` and `cancelled`.
- Receiving a return restocks the returned quantities and writes a stock movement.
- Refund is currently recorded manually; the order payment status moves to
  `refunded` or `partially_refunded` when the admin marks it refunded.

### Stock integrity fix

COD orders are now **committed at order placement** instead of only holding
stock. Previously, a COD hold could expire and oversell the product while the
order waited for delivery. Cancellation and returns now restock committed
stock correctly.

## API summary

```
POST   /coupons/validate/

GET    /wishlist/
POST   /wishlist/toggle/
DELETE /wishlist/items/<id>/

GET    /reviews/products/<id>/
GET    /reviews/products/<id>/eligibility/
POST   /reviews/products/<id>/create/

GET/POST /orders/<number>/returns/
GET      /orders/admin/returns/
GET/PATCH /orders/admin/returns/<id>/
```

## Tests

```bash
cd tools-ecom-back
uv run python manage.py test
```

Coverage includes coupon scope/limits/expiry/first-order/COD rules, coupon
redemption idempotency, wishlist toggling/privacy, verified reviews and
moderation defaults, return eligibility/quantity limits, admin return flow,
restocking and refund status.

```bash
cd yessare-front
npm run typecheck
npm run build
```

## Deferred

- Abandoned-cart recovery emails/WhatsApp.
- Customer profile editing UI (API exists).
- Partial cancellations.
- Review images.
- Automated refunds through Razorpay (blocked on credentials).
- Coupon/returns management screens in the Next admin (Django admin covers coupons/reviews today).

## Next

- Phase 2: Razorpay when credentials are available.
- Phase 5: SEO, analytics, security hardening, httpOnly sessions, lint cleanup.
