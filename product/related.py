"""Related-product recommendations.

Order of preference:

1. Staff-curated related products, in their saved order.
2. Automatic picks scored by shared categories, same brand, price proximity,
   recent sales and rating.
3. Bestselling active products as a final fallback.
"""

from django.db.models import Avg, Count, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from orders.models import OrderItem
from reviews.models import Review

from .models.product import Product, RelatedProduct

EXCLUDED_ORDER_STATUSES = [
    "cancelled",
    "returned",
    "refunded",
    "rto",
    "payment_failed",
]


def _product_stats():
    reviews = (
        Review.objects.filter(product=OuterRef("pk"), is_approved=True)
        .values("product")
        .annotate(average=Avg("rating"), total=Count("id"))
    )
    sold = (
        OrderItem.objects.filter(product=OuterRef("pk"))
        .exclude(order__status__in=EXCLUDED_ORDER_STATUSES)
        .values("product")
        .annotate(total=Sum("quantity"))
    )
    return {
        "rating_average": Subquery(reviews.values("average")[:1]),
        "review_count": Coalesce(
            Subquery(reviews.values("total")[:1]), Value(0)
        ),
        "sold_count": Coalesce(Subquery(sold.values("total")[:1]), Value(0)),
    }


def _candidate_pool(product, exclude_ids):
    categories = list(product.categories.values_list("id", flat=True))
    relevance = Q(brand_id=product.brand_id)
    if categories:
        relevance |= Q(categories__id__in=categories)

    return (
        Product.objects.filter(is_active=True, price__isnull=False)
        .exclude(pk__in=exclude_ids)
        .filter(relevance)
        .select_related("brand", "price", "thumbnail")
        .prefetch_related("images", "categories")
        .annotate(**_product_stats())
        .distinct()
        .order_by("-sold_count", "-rating_average", "-id")
    )


def _bestseller_pool(exclude_ids):
    return (
        Product.objects.filter(is_active=True, price__isnull=False)
        .exclude(pk__in=exclude_ids)
        .select_related("brand", "price", "thumbnail")
        .prefetch_related("images", "categories")
        .annotate(**_product_stats())
        .order_by("-sold_count", "-rating_average", "-id")
    )


def _price(candidate):
    try:
        return float(candidate.price.selling_price)
    except (AttributeError, TypeError, ValueError):
        return 0.0


def _score_candidates(product, candidates, category_ids):
    base_price = _price(product)

    scored = []
    for candidate in candidates:
        candidate_categories = {
            category.id for category in candidate.categories.all()
        }
        shared = len(category_ids & candidate_categories)
        same_brand = (
            1 if product.brand_id and candidate.brand_id == product.brand_id else 0
        )
        price = _price(candidate)
        delta = (
            abs(price - base_price) / base_price if base_price > 0 else 1.0
        )
        price_score = max(0.0, 1.0 - (delta / 0.5))
        sold_score = min(float(candidate.sold_count or 0), 20.0) / 20.0
        rating_score = min(float(candidate.rating_average or 0), 5.0) / 5.0

        score = (
            shared * 4.0
            + same_brand * 3.0
            + price_score * 2.0
            + sold_score * 0.6
            + rating_score * 0.4
        )
        if (candidate.stock or 0) <= 0:
            score -= 0.75

        scored.append(
            (
                score,
                shared,
                same_brand,
                price_score,
                float(candidate.sold_count or 0),
                float(candidate.rating_average or 0),
                candidate,
            )
        )

    scored.sort(
        key=lambda row: (
            row[0],
            row[1],
            row[2],
            row[3],
            row[4],
            row[5],
            -row[6].pk,
        ),
        reverse=True,
    )
    return [row[6] for row in scored]


def related_products_detail(product: Product, limit: int = 5):
    try:
        limit = int(limit or 5)
    except (TypeError, ValueError):
        limit = 5
    limit = max(1, min(limit, 12))

    manual_links = list(
        RelatedProduct.objects.filter(
            source=product, product__is_active=True
        )
        .exclude(product=product)
        .select_related("product")
        .order_by("position", "id")[:limit]
    )
    manual = [link.product for link in manual_links]
    manual_ids = [item.pk for item in manual]

    if len(manual) >= limit:
        return {"manual": manual, "auto": [], "resolved": manual[:limit]}

    category_ids = set(product.categories.values_list("id", flat=True))
    exclude_ids = {product.pk, *manual_ids}

    candidates = list(_candidate_pool(product, exclude_ids)[: max(limit * 8, 40)])
    auto = _score_candidates(product, candidates, category_ids)

    if len(auto) < limit - len(manual):
        seen = {item.pk for item in auto}
        fillers = _bestseller_pool(exclude_ids | seen).order_by(
            "-sold_count", "-rating_average", "-id"
        )[: limit - len(manual) - len(auto)]
        auto.extend(fillers)

    auto = auto[: max(0, limit - len(manual))]
    return {"manual": manual, "auto": auto, "resolved": (manual + auto)[:limit]}


def related_products(product: Product, limit: int = 5):
    return related_products_detail(product, limit)["resolved"]
