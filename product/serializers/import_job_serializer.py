from rest_framework import serializers
from ..models.import_job import ImportJob


class ImportJobListSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImportJob
        fields = [
            "id",
            "original_name",
            "status",
            "total_rows",
            "rows_processed",
            "created_count",
            "updated_count",
            "failed_count",
            "images_attached",
            "dry_run",
            "created_at",
            "started_at",
            "completed_at",
        ]


class ImportJobDetailSerializer(serializers.ModelSerializer):
    has_image_zip = serializers.SerializerMethodField()

    class Meta:
        model = ImportJob
        fields = [
            "id",
            "original_name",
            "status",
            "total_rows",
            "rows_processed",
            "created_count",
            "updated_count",
            "failed_count",
            "dry_run",
            "committed_job_id",
            "results",
            "errors",
            "warnings",
            "has_image_zip",
            "images_total",
            "images_matched",
            "images_attached",
            "unmatched_images",
            "created_at",
            "started_at",
            "completed_at",
        ]

    def get_has_image_zip(self, obj):
        return bool(obj.image_zip)
