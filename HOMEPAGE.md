# Homepage merchandising

The homepage merchandising area is managed from **Admin → Homepage**
(`/admin/offer_section`). Staff decide which sections appear, their order and
how each section chooses its products, categories or brands.

This follows the same model as Shopify-style storefront sections: a section has
a display type, a content source, a limit and a layout. The theme renders the
sections in the order staff set.

## Section types

| Type | What it renders |
|---|---|
| Products | Product cards, as a rail or a grid |
| Categories | Category cards with image, count and starting price |
| Brands | Brand tiles with logo and name |

## Content sources

### Products

| Source | Rule |
|---|---|
| Manual selection | Exactly the picked products, in the saved order |
| Bestsellers | Units sold in the chosen window (cancelled/returned/refunded orders excluded), then rating, then newest |
| New arrivals | Newest by `Product.created_at`, then id |
| Deals | Selling price below MRP, highest discount first; optional minimum discount |
| Category | Active products in the chosen category, using the section's secondary sort |
| Brand | Active products for the chosen brand, using the secondary sort |
| All active | Every active product, using the secondary sort |

Bestsellers fall back to the newest products when the store does not yet have
enough sales history, so the rail is never empty on a new catalogue.

### Categories and brands

Both can be **manual** (staff pick and order) or **automatic**:

- Categories: every active category that has active products.
- Brands: active brands marked for the shop, favourites first.

## Secondary sort

Used by category, brand and “all active” sources:

- Newest first
- Bestselling first
- Price low → high
- Price high → low
- Top rated

## Display settings

- Eyebrow, title, description
- Rail or grid
- Maximum items (1–48)
- CTA label and URL
- Draft/hidden vs live
- Drag-and-drop page order

## API

Public:

```
GET /home/all/
GET /home/sections/<id>/products/
```

Admin (staff token, admin role for writes):

```
GET   /home/all/?include_inactive=true
POST  /home/sections/create/
PATCH /home/sections/update/<id>/
DELETE /home/sections/delete/<id>/
PATCH /home/sections/reorder/
```

Manual selections are sent as `product_ids`, `category_ids` and `brand_ids`;
their array order becomes the display order.
