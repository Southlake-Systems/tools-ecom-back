from django.db.models import Avg, Count
from rest_framework import serializers

from ..models.product import Product, ProductPrice, ProductImage
from brands.models import Brand
from .product_serializer import FeatureSerializer, SpecificationSerializer
from .category_serializer import CategorySerializer


def resolve_image_url(product_image, request=None):
    """Return the best available URL for a product image."""
    if not product_image:
        return None

    variant = product_image.variants.filter(quality="MID").first()
    if variant and variant.file:
        url = variant.file.url
    elif product_image.original:
        url = product_image.original.url
    else:
        return None

    if request:
        return request.build_absolute_uri(url)
    return url


class ProductPriceSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductPrice
        fields = ["mrp", "selling_price", "discount_rate"]


class BrandSerializers(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = ["id", "name", "slug"]


class ProductPageSerializer(serializers.ModelSerializer):
    specification = SpecificationSerializer(many=True, read_only=True)
    features = FeatureSerializer(many=True, read_only=True)
    price = ProductPriceSerializer(read_only=True)
    brand = BrandSerializers(read_only=True)
    categories = CategorySerializer(many=True, read_only=True)
    image = serializers.SerializerMethodField()
    thumbnail = serializers.SerializerMethodField()
    is_in_stock = serializers.BooleanField(read_only=True)
    rating_average = serializers.SerializerMethodField()
    review_count = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "slug",
            "sku",
            "supplier_code",
            "name",
            "brand",
            "description",
            "model_number",
            "stock",
            "is_in_stock",
            "is_active",
            "price",
            "categories",
            "warranty",
            "features",
            "specification",
            "image",
            "thumbnail",
            "rating_average",
            "review_count",
            "hsn_code",
            "gst_rate",
            "price_includes_tax",
            "weight_grams",
            "length_cm",
            "width_cm",
            "height_cm",
            "low_stock_threshold",
        ]

    def get_rating_average(self, obj):
        # List views annotate this to avoid a query per product.
        value = getattr(obj, "rating_average", None)
        if value is not None:
            return round(float(value), 1)

        aggregate = obj.reviews.filter(is_approved=True).aggregate(
            average=Avg("rating")
        )
        if aggregate["average"] is None:
            return None
        return round(float(aggregate["average"]), 1)

    def get_review_count(self, obj):
        value = getattr(obj, "review_count", None)
        if value is not None:
            return int(value)

        return obj.reviews.filter(is_approved=True).count()

    def get_image(self, obj):
        request = self.context.get("request")
        result = []

        for product_image in obj.images.all():
            url = resolve_image_url(product_image, request)
            if url:
                result.append({"id": product_image.id, "url": url})

        return result

    def get_thumbnail(self, obj):
        request = self.context.get("request")
        product_image = obj.thumbnail or obj.images.first()
        return resolve_image_url(product_image, request)
