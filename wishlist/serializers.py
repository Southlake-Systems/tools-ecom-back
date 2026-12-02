from rest_framework import serializers

from cart.serializers import CartProductSerializer

from .models import WishlistItem


class WishlistItemSerializer(serializers.ModelSerializer):
    product = CartProductSerializer(read_only=True)

    class Meta:
        model = WishlistItem
        fields = ["id", "product", "created_at"]


class WishlistToggleSerializer(serializers.Serializer):
    product_id = serializers.IntegerField()
