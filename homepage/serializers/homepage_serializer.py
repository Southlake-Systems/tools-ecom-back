from rest_framework import serializers

from brands.models import Brand
from product.models.category import Category
from product.models.product import Product
from product.serializers.category_serializer import StorefrontCategorySerializer
from product.serializers.home_page import HomeProductSerializer

from ..models import (
    HomeSection,
    SectionBrand,
    SectionCategory,
    SectionProduct,
)
from ..services import resolve_brands, resolve_categories, resolve_products


class HomeBrandSerializer(serializers.ModelSerializer):
    image = serializers.SerializerMethodField()

    class Meta:
        model = Brand
        fields = ["id", "name", "slug", "image", "description"]

    def get_image(self, obj):
        request = self.context.get("request")
        image = obj.image_medium or obj.image_original or obj.image_thumbnail
        if not image:
            return None
        return request.build_absolute_uri(image.url) if request else image.url


class HomeSectionSerializer(serializers.ModelSerializer):
    products = serializers.SerializerMethodField()
    categories = serializers.SerializerMethodField()
    brands = serializers.SerializerMethodField()
    resolved_count = serializers.SerializerMethodField()

    class Meta:
        model = HomeSection
        fields = [
            "id",
            "title",
            "eyebrow",
            "description",
            "section_type",
            "source",
            "layout",
            "limit",
            "sort_by",
            "cta_label",
            "cta_url",
            "order",
            "is_active",
            "products",
            "categories",
            "brands",
            "resolved_count",
        ]

    def _content(self, obj):
        if not hasattr(obj, "_resolved_content"):
            if obj.section_type == HomeSection.SectionType.CATEGORIES:
                obj._resolved_content = {
                    "categories": resolve_categories(obj)
                }
            elif obj.section_type == HomeSection.SectionType.BRANDS:
                obj._resolved_content = {"brands": resolve_brands(obj)}
            else:
                obj._resolved_content = {"products": resolve_products(obj)}
        return obj._resolved_content

    def _limit(self, obj):
        requested = self.context.get("count") or 0
        if requested:
            return min(obj.limit or 10, int(requested))
        return obj.limit or 10

    def get_products(self, obj):
        if obj.section_type != HomeSection.SectionType.PRODUCTS:
            return []
        products = self._content(obj).get("products", [])[: self._limit(obj)]
        return HomeProductSerializer(
            products, many=True, context=self.context
        ).data

    def get_categories(self, obj):
        if obj.section_type != HomeSection.SectionType.CATEGORIES:
            return []
        categories = self._content(obj).get("categories", [])[
            : self._limit(obj)
        ]
        return StorefrontCategorySerializer(
            categories, many=True, context=self.context
        ).data

    def get_brands(self, obj):
        if obj.section_type != HomeSection.SectionType.BRANDS:
            return []
        brands = self._content(obj).get("brands", [])[: self._limit(obj)]
        return HomeBrandSerializer(brands, many=True, context=self.context).data

    def get_resolved_count(self, obj):
        content = self._content(obj)
        items = next(iter(content.values()), [])
        return len(items[: self._limit(obj)])


class HomeSectionAdminSerializer(HomeSectionSerializer):
    category_name = serializers.CharField(
        source="category.name", read_only=True, default=""
    )
    brand_name = serializers.CharField(
        source="brand.name", read_only=True, default=""
    )
    manual_product_ids = serializers.SerializerMethodField()
    manual_category_ids = serializers.SerializerMethodField()
    manual_brand_ids = serializers.SerializerMethodField()
    updated_at = serializers.DateTimeField(read_only=True)

    class Meta(HomeSectionSerializer.Meta):
        fields = HomeSectionSerializer.Meta.fields + [
            "category",
            "category_name",
            "brand",
            "brand_name",
            "sales_window_days",
            "min_discount_percent",
            "manual_product_ids",
            "manual_category_ids",
            "manual_brand_ids",
            "created_at",
            "updated_at",
        ]

    def get_manual_product_ids(self, obj):
        return list(
            obj.section_products.order_by("position", "id").values_list(
                "product_id", flat=True
            )
        )

    def get_manual_category_ids(self, obj):
        return list(
            obj.section_categories.order_by("position", "id").values_list(
                "category_id", flat=True
            )
        )

    def get_manual_brand_ids(self, obj):
        return list(
            obj.section_brands.order_by("position", "id").values_list(
                "brand_id", flat=True
            )
        )


def _sync_links(section, product_ids=None, category_ids=None, brand_ids=None):
    if product_ids is not None:
        SectionProduct.objects.filter(section=section).delete()
        valid = set(
            Product.objects.filter(pk__in=product_ids).values_list("pk", flat=True)
        )
        SectionProduct.objects.bulk_create(
            [
                SectionProduct(section=section, product_id=pk, position=index)
                for index, pk in enumerate(product_ids)
                if pk in valid
            ]
        )

    if category_ids is not None:
        SectionCategory.objects.filter(section=section).delete()
        valid = set(
            Category.objects.filter(pk__in=category_ids).values_list("pk", flat=True)
        )
        SectionCategory.objects.bulk_create(
            [
                SectionCategory(section=section, category_id=pk, position=index)
                for index, pk in enumerate(category_ids)
                if pk in valid
            ]
        )

    if brand_ids is not None:
        SectionBrand.objects.filter(section=section).delete()
        valid = set(
            Brand.objects.filter(pk__in=brand_ids).values_list("pk", flat=True)
        )
        SectionBrand.objects.bulk_create(
            [
                SectionBrand(section=section, brand_id=pk, position=index)
                for index, pk in enumerate(brand_ids)
                if pk in valid
            ]
        )


class HomeSectionWriteSerializer(serializers.ModelSerializer):
    product_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, write_only=True
    )
    category_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, write_only=True
    )
    brand_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, write_only=True
    )

    class Meta:
        model = HomeSection
        fields = [
            "id",
            "title",
            "eyebrow",
            "description",
            "section_type",
            "source",
            "category",
            "brand",
            "limit",
            "sales_window_days",
            "min_discount_percent",
            "sort_by",
            "layout",
            "cta_label",
            "cta_url",
            "order",
            "is_active",
            "product_ids",
            "category_ids",
            "brand_ids",
        ]

    def validate_limit(self, value):
        if value < 1 or value > 48:
            raise serializers.ValidationError("Choose between 1 and 48 items.")
        return value

    def validate(self, attrs):
        instance = self.instance
        section_type = attrs.get(
            "section_type",
            instance.section_type if instance else HomeSection.SectionType.PRODUCTS,
        )
        source = attrs.get(
            "source",
            instance.source if instance else HomeSection.Source.MANUAL,
        )
        category = attrs.get(
            "category", instance.category if instance else None
        )
        brand = attrs.get("brand", instance.brand if instance else None)

        if section_type == HomeSection.SectionType.PRODUCTS:
            if source == HomeSection.Source.CATEGORY and not category:
                raise serializers.ValidationError(
                    {"category": "Pick the category this section should show."}
                )
            if source == HomeSection.Source.BRAND and not brand:
                raise serializers.ValidationError(
                    {"brand": "Pick the brand this section should show."}
                )
        elif source not in (
            HomeSection.Source.MANUAL,
            HomeSection.Source.ALL,
        ):
            raise serializers.ValidationError(
                {
                    "source": "Categories and brands sections can be manual or automatic only."
                }
            )

        return attrs

    def create(self, validated_data):
        product_ids = validated_data.pop("product_ids", None)
        category_ids = validated_data.pop("category_ids", None)
        brand_ids = validated_data.pop("brand_ids", None)

        section = HomeSection.objects.create(**validated_data)
        _sync_links(section, product_ids, category_ids, brand_ids)
        return section

    def update(self, instance, validated_data):
        product_ids = validated_data.pop("product_ids", None)
        category_ids = validated_data.pop("category_ids", None)
        brand_ids = validated_data.pop("brand_ids", None)

        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()

        _sync_links(instance, product_ids, category_ids, brand_ids)
        return instance
