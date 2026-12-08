from django.db.models import Min
from rest_framework import serializers

from ..models.category import Category
from ..models.product import Product


class CategorySerializer(serializers.ModelSerializer):
    product_count = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ["id", "name", "product_count"]
        extra_kwargs = {
            "name": {"required": True},
        }

    def get_product_count(self, obj):
        return obj.products.count()


class StorefrontCategorySerializer(serializers.ModelSerializer):
    """Category data used by the storefront navigation and homepage grid."""

    product_count = serializers.SerializerMethodField()
    image = serializers.SerializerMethodField()
    min_price = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "product_count", "image", "min_price"]

    def get_product_count(self, obj):
        return obj.products.filter(is_active=True).count()

    def get_image(self, obj):
        product = (
            Product.objects.filter(categories=obj, is_active=True)
            .exclude(images__isnull=True)
            .select_related("thumbnail")
            .order_by("-id")
            .first()
        )
        if not product:
            return None

        image = product.thumbnail or product.images.first()
        if not image:
            return None

        variant = image.variants.filter(quality="MID").first()
        if variant and variant.file:
            url = variant.file.url
        elif image.original:
            url = image.original.url
        else:
            return None

        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url

    def get_min_price(self, obj):
        aggregate = Product.objects.filter(
            categories=obj,
            is_active=True,
            price__isnull=False,
        ).aggregate(min_price=Min("price__selling_price"))
        value = aggregate["min_price"]
        return float(value) if value is not None else None
