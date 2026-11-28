from rest_framework import serializers

from .models import Order, OrderItem, OrderStatusEvent, Payment


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product",
            "product_name",
            "sku",
            "hsn_code",
            "image_url",
            "mrp",
            "unit_price",
            "quantity",
            "tax_rate",
            "price_includes_tax",
            "tax_amount",
            "line_total",
        ]


class OrderStatusEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderStatusEvent
        fields = ["id", "from_status", "to_status", "note", "created_at"]


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = [
            "id",
            "gateway",
            "gateway_order_id",
            "gateway_payment_id",
            "amount",
            "currency",
            "status",
            "method",
            "created_at",
        ]


class OrderListSerializer(serializers.ModelSerializer):
    item_count = serializers.SerializerMethodField()
    first_item = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "number",
            "status",
            "payment_status",
            "payment_method",
            "fulfillment_type",
            "grand_total",
            "currency",
            "item_count",
            "first_item",
            "placed_at",
            "created_at",
        ]

    def get_item_count(self, obj):
        return sum(item.quantity for item in obj.items.all())

    def get_first_item(self, obj):
        item = obj.items.first()
        if not item:
            return None
        return {
            "product_name": item.product_name,
            "image_url": item.image_url,
            "quantity": item.quantity,
        }


class OrderDetailSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    status_events = OrderStatusEventSerializer(many=True, read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)
    shipping_address = serializers.SerializerMethodField()
    is_cancellable = serializers.BooleanField(read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "number",
            "email",
            "phone",
            "status",
            "payment_status",
            "payment_method",
            "fulfillment_type",
            "shipping_address",
            "items",
            "status_events",
            "payments",
            "subtotal",
            "discount_total",
            "tax_total",
            "shipping_total",
            "cod_fee",
            "grand_total",
            "currency",
            "coupon_code",
            "customer_note",
            "is_cancellable",
            "placed_at",
            "confirmed_at",
            "cancelled_at",
            "delivered_at",
            "created_at",
            "updated_at",
        ]

    def get_shipping_address(self, obj):
        return obj.shipping_address
