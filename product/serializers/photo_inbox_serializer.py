from rest_framework import serializers

from ..models.photo_inbox import PhotoAsset


def _url(field, request):
    if not field:
        return None
    try:
        url = field.url
    except Exception:
        return None
    return request.build_absolute_uri(url) if request else url


class PhotoAssetSerializer(serializers.ModelSerializer):
    thumbnail_url = serializers.SerializerMethodField()
    file_url = serializers.SerializerMethodField()
    assigned_product_name = serializers.CharField(
        source="assigned_product.name", read_only=True, default=""
    )
    assigned_product_code = serializers.CharField(
        source="assigned_product.supplier_code", read_only=True, default=""
    )

    class Meta:
        model = PhotoAsset
        fields = [
            "id",
            "original_name",
            "source",
            "kind",
            "status",
            "brochure_name",
            "page_number",
            "folder_hint",
            "page_text",
            "caption_text",
            "suggested_products",
            "assigned_product",
            "assigned_product_name",
            "assigned_product_code",
            "thumbnail_url",
            "file_url",
            "created_at",
        ]

    def get_thumbnail_url(self, obj):
        return _url(obj.thumbnail or obj.file, self.context.get("request"))

    def get_file_url(self, obj):
        return _url(obj.file, self.context.get("request"))


class PhotoAssetCompactSerializer(serializers.ModelSerializer):
    thumbnail_url = serializers.SerializerMethodField()

    class Meta:
        model = PhotoAsset
        fields = ["id", "original_name", "status", "thumbnail_url"]

    def get_thumbnail_url(self, obj):
        return _url(obj.thumbnail or obj.file, self.context.get("request"))
