# Yessare API

Django + DRF backend for the Yessare tools storefront and admin panel.

## Stack

- Django 6 + Django REST Framework
- Postgres 16
- Redis + Celery (image processing, bulk imports, background work)
- JWT auth (separate staff and customer realms)
- S3 or local media storage

## Apps

| App | Responsibility |
|---|---|
| `accounts` | Staff login, RBAC roles, permissions |
| `customers` | Google customer login, profiles, addresses |
| `cart` | Customer cart and line items |
| `product` | Products, prices, images, categories, bulk import |
| `brands` | Brands and logos |
| `homepage` | Merchandising sections |
| `orders` | Orders, order snapshots, payments, shipments, returns, stock reservations/ledger |
| `shipping` | Delivery zones, pincode serviceability and fees |
| `promotions` | Coupons and redemptions |
| `wishlist` | Customer saved products |
| `reviews` | Verified-purchase product reviews |
| `whatsapp` | Meta WhatsApp Cloud API webhook and menu bot |
| `catalogure` | Local product-photo capture utility |

## Quick start

```bash
cp .env.example .env
uv sync
uv run python manage.py migrate
uv run python manage.py runserver
```

Celery worker:

```bash
uv run celery -A config worker --loglevel=info
```

## Tests

```bash
uv run python manage.py test
```

CI runs the same command against a Postgres service.

## Docs

- [PHASE0.md](./PHASE0.md) — commerce foundation
- [PHASE1.md](./PHASE1.md) — cart, COD checkout, orders and admin fulfillment
- [PHASE3.md](./PHASE3.md) — delivery zones, serviceability and shipment tracking
- [PHASE4.md](./PHASE4.md) — coupons, wishlist, reviews and returns
- [STOCK_IMPORT.md](./STOCK_IMPORT.md) — staged supplier stock-report import
- [PHOTO_INBOX.md](./PHOTO_INBOX.md) — bulk photos and brochure PDFs, no renaming
- [HOMEPAGE.md](./HOMEPAGE.md) — homepage builder and merchandising rules
- [ROADMAP.md](./ROADMAP.md) — multi-phase plan through v1
- [DEPLOY.md](./DEPLOY.md) — Docker/nginx deployment

## Main API prefixes

```
/auth/       staff login and token refresh
/customer/   Google customer auth, profile, addresses
/orders/     customer order history and cancellation
/product/    catalog, search, images, bulk import
/brand/      brand catalog
/home/       homepage sections
/shipping/   pincode serviceability
/coupons/    coupon validation
/wishlist/   customer wishlist
/reviews/    product reviews
/whatsapp/   Meta webhook
```
