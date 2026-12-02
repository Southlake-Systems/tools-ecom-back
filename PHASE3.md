# Phase 3 — Delivery, serviceability and tracking

Status: **Phase 3.1 implemented and tested** (backend: 63 tests passing; frontend: typecheck + build passing). Real carrier API integration is still pending.

## Why this phase is being built before Razorpay

Razorpay credentials are not available yet. Delivery zones, pincode
serviceability and shipment tracking do not depend on external credentials, so
they can ship now. Razorpay will be added when the keys arrive without
changing the order or delivery model.

## What shipped

### Delivery zones

- New `shipping` app with `DeliveryZone`.
- A zone defines:
  - name and pincode prefixes
  - priority and default fallback
  - local delivery / courier / pickup availability
  - local and courier fees
  - free-delivery threshold
  - ETA range
  - COD availability
- Seeded zones:
  - **Local delivery — Kollam** — prefixes `690`, `691`; local + courier + pickup; local fee ₹50; free above ₹2,000; ETA 1–2 days.
  - **Kerala** — prefixes `67`, `68`, `69`; courier + pickup; courier fee ₹120; free above ₹3,000; ETA 3–5 days.
  - **Rest of India** — default zone; courier + pickup; courier fee ₹180; free above ₹5,000; ETA 5–7 days.
- Zones are editable in Django admin: http://localhost:8000/admin/shipping/deliveryzone/

### Serviceability

- `GET /shipping/serviceability/?pincode=691001&subtotal=2500`
- Returns:
  - serviceable / not serviceable
  - matched zone and ETA
  - available methods with fees
  - COD availability
- Checkout now uses the database zones instead of hardcoded settings.
- COD is rejected at quote/order time when the zone disables it.

### Shipments and tracking

- `Shipment` and `ShipmentEvent` models linked to an order.
- Admin can create/update a shipment with:
  - carrier
  - service
  - tracking / AWB number
  - status
  - notes
- Admin can append tracking events with location and note.
- Shipment statuses: `pending`, `picked_up`, `in_transit`, `out_for_delivery`, `delivered`, `rto`, `cancelled`.
- Customer order detail includes the shipment and full event timeline.
- Admin order detail includes shipment forms and event history.

### Storefront

- Pincode checker on the product page.
- Checkout shows the matched zone, ETA and delivery fee.
- Checkout warns and blocks COD if the zone does not support it.
- Customer order page shows shipment tracking.
- Admin order page manages carrier/tracking and events.

## New API summary

```
GET    /shipping/serviceability/?pincode=<pincode>&subtotal=<amount>

GET    /orders/admin/<id>/shipment/
POST   /orders/admin/<id>/shipment/
PATCH  /orders/admin/<id>/shipment/
POST   /orders/admin/<id>/shipment/events/
```

Order detail responses now include a `shipment` object (or `null`).

## Tests

```bash
cd tools-ecom-back
uv run python manage.py test
```

Coverage includes zone priority/default matching, local/Kerala/rest-of-India
serviceability, free-delivery thresholds, invalid pincodes, shipment creation,
tracking events and customer/admin access control.

```bash
cd yessare-front
npm run typecheck
npm run build
```

## Not yet implemented

- Shiprocket / Delhivery API integration.
- Label and AWB generation.
- Carrier tracking webhooks.
- NDR / RTO automation.
- Weight- and dimension-based rate calculation.
- Delivery slot selection.
- Automatic order status sync from shipment events.

These require carrier credentials/API access and can be added behind a
`shipping` provider adapter without changing the current models.

## Next

- Phase 2: Razorpay when credentials are available.
- Phase 4: coupons, reviews, wishlist, returns and refunds.
- Phase 5: SEO, analytics, security hardening and lint cleanup.
