from rest_framework import serializers

from ..models.catalog_import import CatalogImportJob, CatalogImportRow


class CatalogImportRowSerializer(serializers.ModelSerializer):
    brand_id = serializers.IntegerField(source="brand.id", read_only=True)
    image_count = serializers.SerializerMethodField()

    class Meta:
        model = CatalogImportRow
        fields = [
            "id",
            "row_number",
            "row_numbers",
            "item_code",
            "item_name",
            "group_key",
            "source_rows",
            "quantity",
            "rate",
            "rate_min",
            "rate_max",
            "rate_values",
            "brand_id",
            "brand_name",
            "brand_alias",
            "brand_candidate",
            "brand_confidence",
            "brand_source",
            "status",
            "issues",
            "image_matched",
            "image_count",
            "product_id",
        ]

    def get_image_count(self, obj):
        return len(obj.image_names or [])


class CatalogImportJobListSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(
        source="created_by.username", read_only=True, default=None
    )

    class Meta:
        model = CatalogImportJob
        fields = [
            "id",
            "original_name",
            "source",
            "status",
            "total_rows",
            "valid_rows",
            "product_count",
            "duplicate_rows",
            "branded_count",
            "unbranded_count",
            "missing_price_count",
            "products_processed",
            "created_count",
            "updated_count",
            "failed_count",
            "images_total",
            "images_matched",
            "image_rows_matched",
            "image_rows_unmatched",
            "created_by_name",
            "created_at",
            "started_at",
            "completed_at",
        ]


class CatalogImportJobSerializer(CatalogImportJobListSerializer):
    progress = serializers.SerializerMethodField()

    class Meta(CatalogImportJobListSerializer.Meta):
        fields = CatalogImportJobListSerializer.Meta.fields + [
            "skipped_rows",
            "stats",
            "brand_summary",
            "unmatched_brands",
            "unmatched_images",
            "errors",
            "images_attached",
            "progress",
        ]

    def get_progress(self, obj):
        if not obj.product_count:
            return 0
        if obj.status == CatalogImportJob.Status.DONE:
            return 100
        return min(
            100, round((obj.products_processed / obj.product_count) * 100, 1)
        )
