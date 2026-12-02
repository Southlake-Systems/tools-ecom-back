from rest_framework import serializers

from brands.models import Brand
from product.serializers.product_page_serializer import resolve_image_url
from product.serializers.product_serializer import ProductPriceSerializer

from .services import build_cart


class CartBrandSerializer(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = ["id", "name", "slug"]


class CartProductSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    slug = serializers.CharField()
    brand = CartBrandSerializer(read_only=True)
    price = ProductPriceSerializer(read_only=True)
    thumbnail = serializers.SerializerMethodField()
    stock = serializers.IntegerField()
    available_stock = serializers.SerializerMethodField()
    is_in_stock = serializers.SerializerMethodField()
    is_active = serializers.BooleanField()
    gst_rate = serializers.DecimalField(max_digits=5, decimal_places=2)
    price_includes_tax = serializers.BooleanField()

    def get_thumbnail(self, product):
        request = self.context.get("request")
        return resolve_image_url(product.thumbnail or product.images.first(), request)

    def get_available_stock(self, product):
        # The line serializer already computed this value; this fallback is
        # used if the product is serialized on its own.
        return getattr(product, "_cart_available", product.stock)

    def get_is_in_stock(self, product):
        return self.get_available_stock(product) > 0


class CartLineSerializer(serializers.Serializer):
    id = serializers.IntegerField(source="item.id")
    quantity = serializers.IntegerField()
    unit_price = serializers.DecimalField(max_digits=10, decimal_places=2)
    tax_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    line_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    tax_rate = serializers.DecimalField(max_digits=5, decimal_places=2)
    price_includes_tax = serializers.BooleanField()
    is_available = serializers.BooleanField()
    issue = serializers.CharField(allow_null=True)
    available_stock = serializers.IntegerField(source="available")
    product = serializers.SerializerMethodField()

    def get_product(self, line):
        product = line.product
        product._cart_available = line.available
        return CartProductSerializer(
            product, context=self.context
        ).data


class CartSerializer(serializers.Serializer):
    def to_representation(self, cart):
        summary = build_cart(cart)

        return {
            "id": cart.id,
            "items": CartLineSerializer(
                summary["lines"], many=True, context=self.context
            ).data,
            "item_count": summary["item_count"],
            "subtotal": f"{summary['subtotal']:.2f}",
            "tax_total": f"{summary['tax_total']:.2f}",
            "grand_total": f"{summary['grand_total']:.2f}",
            "currency": "INR",
            "issues": summary["issues"],
        }


class CartItemWriteSerializer(serializers.Serializer):
    product_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1, default=1)


class CartItemUpdateSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=0)
