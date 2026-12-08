from django.db.models import Avg
from rest_framework import serializers

from brands.models import Brand
from ..models.product import Product, ProductPrice


class ProductPriceSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductPrice
        fields = ["mrp", "selling_price", "discount_rate"]


class BrandSerializers(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = ["id", "name", "slug"]


class HomeProductSerializer(serializers.ModelSerializer):
    price = ProductPriceSerializer(read_only=True)
    brand = BrandSerializers(read_only=True)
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
            "name",
            "brand",
            "price",
            "image",
            "thumbnail",
            "stock",
            "is_in_stock",
            "rating_average",
            "review_count",
        ]

    def _image_url(self, obj):
        request = self.context.get("request")
        product_image = obj.thumbnail or obj.images.first()
        if not product_image:
            return None

        variant = product_image.variants.filter(quality="MID").first()
        if variant and variant.file:
            url = variant.file.url
        elif product_image.original:
            url = product_image.original.url
        else:
            return None

        return request.build_absolute_uri(url) if request else url

    def get_image(self, obj):
        return self._image_url(obj)

    def get_thumbnail(self, obj):
        return self._image_url(obj)

    def get_rating_average(self, obj):
        value = getattr(obj, "rating_average", None)
        if value is not None:
            return round(float(value), 1)
        aggregate = obj.reviews.filter(is_approved=True).aggregate(
            average=Avg("rating")
        )
        return (
            round(float(aggregate["average"]), 1)
            if aggregate["average"] is not None
            else None
        )

    def get_review_count(self, obj):
        value = getattr(obj, "review_count", None)
        if value is not None:
            return int(value)
        return obj.reviews.filter(is_approved=True).count()
