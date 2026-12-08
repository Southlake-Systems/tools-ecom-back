from django.db.models import Avg, Count, F, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination

from orders.models import OrderItem
from product.models.product import Product
from reviews.models import Review

from ..serializers.product_page_serializer import ProductPageSerializer

EXCLUDED_ORDER_STATUSES = [
    "cancelled",
    "returned",
    "refunded",
    "rto",
    "payment_failed",
]


class ProductPagination(PageNumberPagination):
    page_size = 15
    page_size_query_param = "page_size"
    max_page_size = 48


def review_stats():
    return (
        Review.objects.filter(product=OuterRef("pk"), is_approved=True)
        .values("product")
        .annotate(average=Avg("rating"), total=Count("id"))
    )


def sold_stats():
    return (
        OrderItem.objects.filter(product=OuterRef("pk"))
        .exclude(order__status__in=EXCLUDED_ORDER_STATUSES)
        .values("product")
        .annotate(total=Sum("quantity"))
    )


class ProductListView(ListAPIView):
    serializer_class = ProductPageSerializer
    pagination_class = ProductPagination

    def get_queryset(self):
        qs = (
            Product.objects
            .select_related("brand", "price", "thumbnail")
            .prefetch_related("images", "categories")
        )

        # Storefront sees active products only. Staff can request inactive
        # rows for the admin table with ?include_inactive=true.
        user = self.request.user
        is_staff = bool(
            user
            and user.is_authenticated
            and (user.is_staff or user.is_superuser)
        )
        include_inactive = (
            self.request.query_params.get("include_inactive") == "true"
            and is_staff
        )
        if not include_inactive:
            qs = qs.filter(is_active=True)

        # Ratings/sales are subqueries so they never multiply each other when
        # both relations are aggregated in the same query.
        stats = review_stats()
        qs = qs.annotate(
            rating_average=Subquery(stats.values("average")[:1]),
            review_count=Coalesce(
                Subquery(stats.values("total")[:1]), Value(0)
            ),
            sold_count=Coalesce(
                Subquery(sold_stats().values("total")[:1]), Value(0)
            ),
        )

        params = self.request.query_params

        category = params.get("category")
        if category:
            if category.isdigit():
                qs = qs.filter(categories__id=category)
            else:
                qs = qs.filter(categories__slug=category)
            qs = qs.distinct()

        brand = params.get("brand")
        if brand:
            if brand.isdigit():
                qs = qs.filter(brand_id=brand)
            else:
                qs = qs.filter(brand__slug=brand)

        min_price = params.get("min_price")
        if min_price:
            try:
                qs = qs.filter(price__selling_price__gte=min_price)
            except (TypeError, ValueError):
                pass

        max_price = params.get("max_price")
        if max_price:
            try:
                qs = qs.filter(price__selling_price__lte=max_price)
            except (TypeError, ValueError):
                pass

        if params.get("in_stock") == "true":
            qs = qs.filter(stock__gt=0)

        if params.get("deals") == "true":
            qs = qs.filter(
                price__mrp__gt=0,
                price__selling_price__lt=F("price__mrp"),
            )

        sort = params.get("sort", "newest")
        ordering = {
            "newest": ["-id"],
            "price_asc": ["price__selling_price", "-id"],
            "price_desc": ["-price__selling_price", "-id"],
            "rating": ["-rating_average", "-review_count", "-id"],
            "bestsellers": ["-sold_count", "-id"],
            "name": ["name"],
        }.get(sort, ["-id"])

        return qs.order_by(*ordering)
