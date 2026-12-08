"""Content resolution for configurable homepage sections.

The rules mirror how hosted storefronts expose merchandising sections:

* Manual sections keep the staff-defined product order.
* Bestsellers rank by units sold in a rolling window, then rating, then recency.
* New arrivals rank by creation date.
* Deals rank by discount percentage and can require a minimum discount.
* Category / brand / all sections use an explicit secondary sort.
* Categories and brands can be picked manually or filled automatically.
"""

from datetime import timedelta

from django.db.models import (
    Avg,
    Case,
    Count,
    ExpressionWrapper,
    F,
    FloatField,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from brands.models import Brand
from orders.models import OrderItem
from product.models.category import Category
from product.models.product import Product
from reviews.models import Review

from .models import HomeSection

EXCLUDED_ORDER_STATUSES = [
    "cancelled",
    "returned",
    "refunded",
    "rto",
    "payment_failed",
]


def _base_products():
    stats = (
        Review.objects.filter(product=OuterRef("pk"), is_approved=True)
        .values("product")
        .annotate(average=Avg("rating"), total=Count("id"))
    )

    return (
        Product.objects.filter(is_active=True)
        .select_related("brand", "price", "thumbnail")
        .prefetch_related("images", "categories")
        .annotate(
            rating_average=Subquery(stats.values("average")[:1]),
            review_count=Coalesce(Subquery(stats.values("total")[:1]), Value(0)),
        )
    )


def _sold_count_annotation(window_days=0):
    sold = (
        OrderItem.objects.filter(product=OuterRef("pk"))
        .exclude(order__status__in=EXCLUDED_ORDER_STATUSES)
        .values("product")
        .annotate(total=Sum("quantity"))
    )
    if window_days:
        sold = sold.filter(
            order__created_at__gte=timezone.now() - timedelta(days=window_days)
        )
    return Coalesce(Subquery(sold.values("total")[:1]), Value(0))


def _apply_sort(qs, sort_by):
    if sort_by == HomeSection.ProductSort.PRICE_LOW:
        return qs.order_by("price__selling_price", "-id")
    if sort_by == HomeSection.ProductSort.PRICE_HIGH:
        return qs.order_by("-price__selling_price", "-id")
    if sort_by == HomeSection.ProductSort.RATING:
        return qs.order_by("-rating_average", "-review_count", "-id")
    if sort_by == HomeSection.ProductSort.BESTSELLERS:
        return qs.annotate(sold_count=_sold_count_annotation()).order_by(
            "-sold_count", "-rating_average", "-id"
        )
    return qs.order_by("-created_at", "-id")


def _manual_products(section, limit):
    links = list(
        section.section_products.select_related("product").all()[:limit]
    )
    ids = [link.product_id for link in links if link.product.is_active]
    if not ids:
        return []

    preserved = Case(
        *[When(pk=pk, then=position) for position, pk in enumerate(ids)],
        output_field=IntegerField(),
    )
    return list(
        _base_products().filter(pk__in=ids).order_by(preserved)
    )


def _bestseller_products(section, limit):
    qs = _base_products().annotate(
        sold_count=_sold_count_annotation(section.sales_window_days)
    )
    products = list(qs.order_by("-sold_count", "-rating_average", "-id")[:limit])

    # A brand-new store has no sales history. Fill the rail with the newest
    # stock rather than showing an empty merchandising section.
    if len(products) < limit:
        seen = {product.pk for product in products}
        fillers = (
            _base_products()
            .exclude(pk__in=seen)
            .order_by("-created_at", "-id")[: limit - len(products)]
        )
        products.extend(fillers)

    return products


def _deal_products(section, limit):
    discount = ExpressionWrapper(
        (F("price__mrp") - F("price__selling_price")) * 100.0
        / F("price__mrp"),
        output_field=FloatField(),
    )
    qs = (
        _base_products()
        .filter(price__mrp__gt=0)
        .filter(price__mrp__gt=F("price__selling_price"))
        .annotate(discount_percent=discount)
    )
    if section.min_discount_percent:
        qs = qs.filter(discount_percent__gte=section.min_discount_percent)
    return list(qs.order_by("-discount_percent", "-id")[:limit])


def resolve_products(section: HomeSection):
    limit = max(1, min(section.limit or 10, 48))
    source = section.source

    if source == HomeSection.Source.MANUAL:
        return _manual_products(section, limit)

    if source == HomeSection.Source.BESTSELLERS:
        return _bestseller_products(section, limit)

    if source == HomeSection.Source.NEW_ARRIVALS:
        return list(_base_products().order_by("-created_at", "-id")[:limit])

    if source == HomeSection.Source.DEALS:
        return _deal_products(section, limit)

    qs = _base_products()

    if source == HomeSection.Source.CATEGORY:
        if not section.category_id:
            return []
        qs = qs.filter(categories=section.category)

    elif source == HomeSection.Source.BRAND:
        if not section.brand_id:
            return []
        qs = qs.filter(brand=section.brand)

    return list(_apply_sort(qs, section.sort_by)[:limit])


def resolve_categories(section: HomeSection):
    limit = max(1, min(section.limit or 10, 48))

    if section.source == HomeSection.Source.MANUAL:
        links = list(section.section_categories.select_related("category")[:limit])
        ids = [link.category_id for link in links if link.category.is_active]
        if not ids:
            return []
        preserved = Case(
            *[When(pk=pk, then=position) for position, pk in enumerate(ids)],
            output_field=IntegerField(),
        )
        return list(Category.objects.filter(pk__in=ids).order_by(preserved))

    return list(
        Category.objects.filter(is_active=True)
        .annotate(active_products=Count("products", filter=Q(products__is_active=True)))
        .filter(active_products__gt=0)
        .order_by("position", "name")[:limit]
    )


def resolve_brands(section: HomeSection):
    limit = max(1, min(section.limit or 10, 48))

    if section.source == HomeSection.Source.MANUAL:
        links = list(section.section_brands.select_related("brand")[:limit])
        ids = [link.brand_id for link in links if link.brand.is_active]
        if not ids:
            return []
        preserved = Case(
            *[When(pk=pk, then=position) for position, pk in enumerate(ids)],
            output_field=IntegerField(),
        )
        return list(Brand.objects.filter(pk__in=ids).order_by(preserved))

    return list(
        Brand.objects.filter(is_active=True, show_on_shop=True).order_by(
            "-favourite", "name"
        )[:limit]
    )


def resolve_section(section: HomeSection):
    if section.section_type == HomeSection.SectionType.CATEGORIES:
        return {"categories": resolve_categories(section)}
    if section.section_type == HomeSection.SectionType.BRANDS:
        return {"brands": resolve_brands(section)}
    return {"products": resolve_products(section)}
