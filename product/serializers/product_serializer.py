from django.db.models import Avg
from rest_framework import serializers
from ..models.product import Product, Specifications, Features, ProductPrice
from ..models.category import Category
from .category_serializer import CategorySerializer


class SpecificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Specifications
        fields = ["id", "name", "spec"]


class FeatureSerializer(serializers.ModelSerializer):
    class Meta:
        model = Features
        fields = ["id", "name"]


class ProductPriceSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductPrice
        fields = ["mrp", "selling_price", "discount_rate"]


class ProductSerializer(serializers.ModelSerializer):

    specifications = SpecificationSerializer(
        source="specification",
        many=True,
        required=False
    )

    features = FeatureSerializer(
        many=True,
        required=False
    )

    price = ProductPriceSerializer(required=False, allow_null=True)

    categories = CategorySerializer(many=True, read_only=True)

    image = serializers.SerializerMethodField()
    thumbnail = serializers.SerializerMethodField()
    is_in_stock = serializers.BooleanField(read_only=True)
    rating_average = serializers.SerializerMethodField()
    review_count = serializers.SerializerMethodField()

    category_ids = serializers.PrimaryKeyRelatedField(
        many=True,
        write_only=True,
        required=False,
        source="categories",
        queryset=Category.objects.all(),
    )

    class Meta:
        model = Product
        fields = [
            "id",
            "slug",
            "sku",
            "name",
            "brand",
            "description",
            "model_number",
            "stock",
            "is_in_stock",
            "is_active",
            "categories",
            "category_ids",
            "warranty",
            "features",
            "specifications",
            "price",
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
        extra_kwargs = {
            "brand": {"required": True},
            "name": {"required": True},
        }

    def get_rating_average(self, obj):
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

        if request:
            return request.build_absolute_uri(url)

        return url

    def get_thumbnail(self, obj):
        return self.get_image(obj)

    def create(self, validated_data):

        specifications_data = validated_data.pop("specification", [])
        features_data = validated_data.pop("features", [])
        price_data = validated_data.pop("price", None)
        categories_data = validated_data.pop("categories", None)

        product = Product.objects.create(**validated_data)

        for spec in specifications_data:
            Specifications.objects.create(
                product=product,
                **spec
            )

        for feature in features_data:
            Features.objects.create(
                product=product,
                **feature
            )

        if price_data:
            ProductPrice.objects.create(
                product=product,
                **price_data
            )

        if categories_data is not None:
            product.categories.set(categories_data)

        return product

    def update(self, instance, validated_data):

        specifications_data = validated_data.pop("specification", None)
        features_data = validated_data.pop("features", None)
        price_data = validated_data.pop("price", None)
        categories_data = validated_data.pop("categories", None)

        # update product fields
        for key, value in validated_data.items():
            setattr(instance, key, value)

        instance.save()

        # replace categories
        if categories_data is not None:
            instance.categories.set(categories_data)

        # replace specifications
        if specifications_data is not None:
            instance.specification.all().delete()

            for spec in specifications_data:
                Specifications.objects.create(
                    product=instance,
                    **spec
                )

        # replace features
        if features_data is not None:
            instance.features.all().delete()

            for feature in features_data:
                Features.objects.create(
                    product=instance,
                    **feature
                )

        # update price
        if price_data is not None:
            ProductPrice.objects.update_or_create(
                product=instance,
                defaults=price_data
            )

        return instance