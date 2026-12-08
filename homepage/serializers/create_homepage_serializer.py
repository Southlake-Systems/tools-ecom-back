from django.db import transaction
from rest_framework import serializers

from brands.models import Brand
from product.models.category import Category
from product.models.product import Product

from ..models import (
    HomeSection,
    SectionBrand,
    SectionCategory,
    SectionProduct,
)


class HomeSectionWriteSerializer(serializers.ModelSerializer):
    product_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False
    )
    category_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False
    )
    brand_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False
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
        extra_kwargs = {
            "title": {"required": True},
        }

    def validate(self, attrs):
        section_type = attrs.get(
            "section_type",
            getattr(self.instance, "section_type", HomeSection.SectionType.PRODUCTS),
        )
        source = attrs.get(
            "source", getattr(self.instance, "source", HomeSection.Source.MANUAL)
        )

        if section_type == HomeSection.SectionType.PRODUCTS:
            if source == HomeSection.Source.CATEGORY and not attrs.get(
                "category", getattr(self.instance, "category", None)
            ):
                raise serializers.ValidationError(
                    {"category": "Choose a category for this source."}
                )
            if source == HomeSection.Source.BRAND and not attrs.get(
                "brand", getattr(self.instance, "brand", None)
            ):
                raise serializers.ValidationError(
                    {"brand": "Choose a brand for this source."}
                )

        if section_type == HomeSection.SectionType.CATEGORIES:
            attrs["category"] = None
            attrs["brand"] = None
        elif section_type == HomeSection.SectionType.BRANDS:
            attrs["category"] = None
            attrs["brand"] = None

        return attrs

    def _validate_ids(self, model, ids, label):
        found = set(model.objects.filter(pk__in=ids).values_list("pk", flat=True))
        missing = sorted(set(ids) - found)
        if missing:
            raise serializers.ValidationError(
                {f"{label}_ids": f"Unknown ids: {missing}"}
            )

    def _sync_products(self, section, ids):
        self._validate_ids(Product, ids, "product")
        SectionProduct.objects.filter(section=section).delete()
        SectionProduct.objects.bulk_create(
            [
                SectionProduct(section=section, product_id=product_id, position=index)
                for index, product_id in enumerate(ids)
            ]
        )

    def _sync_categories(self, section, ids):
        self._validate_ids(Category, ids, "category")
        SectionCategory.objects.filter(section=section).delete()
        SectionCategory.objects.bulk_create(
            [
                SectionCategory(
                    section=section, category_id=category_id, position=index
                )
                for index, category_id in enumerate(ids)
            ]
        )

    def _sync_brands(self, section, ids):
        self._validate_ids(Brand, ids, "brand")
        SectionBrand.objects.filter(section=section).delete()
        SectionBrand.objects.bulk_create(
            [
                SectionBrand(section=section, brand_id=brand_id, position=index)
                for index, brand_id in enumerate(ids)
            ]
        )

    @transaction.atomic
    def create(self, validated_data):
        product_ids = validated_data.pop("product_ids", [])
        category_ids = validated_data.pop("category_ids", [])
        brand_ids = validated_data.pop("brand_ids", [])

        section = HomeSection.objects.create(**validated_data)
        self._sync_products(section, product_ids)
        self._sync_categories(section, category_ids)
        self._sync_brands(section, brand_ids)
        return section

    @transaction.atomic
    def update(self, instance, validated_data):
        product_ids = validated_data.pop("product_ids", None)
        category_ids = validated_data.pop("category_ids", None)
        brand_ids = validated_data.pop("brand_ids", None)

        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()

        if product_ids is not None:
            self._sync_products(instance, product_ids)
        if category_ids is not None:
            self._sync_categories(instance, category_ids)
        if brand_ids is not None:
            self._sync_brands(instance, brand_ids)

        return instance


class AddProductsToSectionSerializer(serializers.Serializer):
    section_id = serializers.IntegerField()
    product_ids = serializers.ListField(child=serializers.IntegerField())

    def create(self, validated_data):
        section_id = validated_data["section_id"]
        product_ids = validated_data["product_ids"]

        existing = set(
            SectionProduct.objects.filter(
                section_id=section_id, product_id__in=product_ids
            ).values_list("product_id", flat=True)
        )
        next_position = (
            SectionProduct.objects.filter(section_id=section_id).count()
        )

        objects = []
        for product_id in product_ids:
            if product_id in existing:
                continue
            objects.append(
                SectionProduct(
                    section_id=section_id,
                    product_id=product_id,
                    position=next_position,
                )
            )
            next_position += 1

        SectionProduct.objects.bulk_create(objects)
        return {"status": "products added"}
