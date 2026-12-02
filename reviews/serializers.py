from rest_framework import serializers

from .models import Review


class ReviewSerializer(serializers.ModelSerializer):
    customer_name = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = [
            "id",
            "customer_name",
            "rating",
            "title",
            "body",
            "created_at",
        ]

    def get_customer_name(self, obj):
        name = obj.customer.full_name or obj.customer.user.email
        return name.split("@")[0] if name and "@" in name else name


class ReviewCreateSerializer(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    title = serializers.CharField(
        required=False, allow_blank=True, max_length=150
    )
    body = serializers.CharField(max_length=3000)
