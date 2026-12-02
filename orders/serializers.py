from rest_framework import serializers

from .models import (
    Order,
    OrderItem,
    OrderStatusEvent,
    Payment,
    ReturnItem,
    ReturnRequest,
    Shipment,
    ShipmentEvent,
)
from .services import order_can_return, returnable_items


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


class ShipmentEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShipmentEvent
        fields = ["id", "status", "location", "note", "created_at"]


class ShipmentSerializer(serializers.ModelSerializer):
    events = ShipmentEventSerializer(many=True, read_only=True)

    class Meta:
        model = Shipment
        fields = [
            "id",
            "carrier",
            "service",
            "tracking_number",
            "status",
            "shipped_at",
            "delivered_at",
            "notes",
            "events",
            "created_at",
            "updated_at",
        ]


class ReturnItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="order_item.product_name")
    sku = serializers.CharField(source="order_item.sku")
    unit_price = serializers.DecimalField(
        source="order_item.unit_price", max_digits=10, decimal_places=2
    )
    line_total = serializers.SerializerMethodField()

    class Meta:
        model = ReturnItem
        fields = [
            "id",
            "order_item",
            "product_name",
            "sku",
            "quantity",
            "unit_price",
            "line_total",
        ]

    def get_line_total(self, obj):
        return f"{obj.order_item.unit_price * obj.quantity:.2f}"


class ReturnRequestSerializer(serializers.ModelSerializer):
    items = ReturnItemSerializer(many=True, read_only=True)
    order_number = serializers.CharField(source="order.number", read_only=True)
    customer_name = serializers.SerializerMethodField()
    customer_email = serializers.SerializerMethodField()

    class Meta:
        model = ReturnRequest
        fields = [
            "id",
            "order_number",
            "customer_name",
            "customer_email",
            "status",
            "reason",
            "customer_note",
            "admin_note",
            "refund_amount",
            "requested_at",
            "resolved_at",
            "items",
        ]

    def get_customer_name(self, obj):
        return (
            obj.order.shipping_contact_name
            or obj.customer.full_name
            or obj.customer.user.email
        )

    def get_customer_email(self, obj):
        return obj.customer.user.email


class ReturnItemWriteSerializer(serializers.Serializer):
    order_item_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class ReturnCreateSerializer(serializers.Serializer):
    items = ReturnItemWriteSerializer(many=True)
    reason = serializers.CharField(max_length=1000)
    note = serializers.CharField(
        required=False, allow_blank=True, max_length=1000
    )


class ReturnStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=ReturnRequest.Status.choices)
    admin_note = serializers.CharField(
        required=False, allow_blank=True, max_length=2000
    )
    refund_amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, min_value=0
    )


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
    customer_name = serializers.SerializerMethodField()
    customer_email = serializers.SerializerMethodField()
    shipment = serializers.SerializerMethodField()
    returns = ReturnRequestSerializer(
        source="return_requests", many=True, read_only=True
    )
    can_return = serializers.SerializerMethodField()
    returnable_items = serializers.SerializerMethodField()
    is_cancellable = serializers.BooleanField(read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "number",
            "email",
            "phone",
            "customer_name",
            "customer_email",
            "status",
            "payment_status",
            "payment_method",
            "fulfillment_type",
            "shipping_address",
            "items",
            "status_events",
            "payments",
            "shipment",
            "returns",
            "can_return",
            "returnable_items",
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

    def get_customer_name(self, obj):
        return (
            obj.shipping_contact_name
            or obj.customer.full_name
            or obj.customer.user.email
        )

    def get_customer_email(self, obj):
        return obj.customer.user.email

    def get_shipment(self, obj):
        try:
            shipment = obj.shipment
        except Shipment.DoesNotExist:
            return None
        return ShipmentSerializer(shipment).data

    def get_can_return(self, obj):
        return order_can_return(obj)

    def get_returnable_items(self, obj):
        return [
            {
                "order_item_id": item.pk,
                "product_name": item.product_name,
                "quantity": item.quantity,
                "returnable_quantity": quantity,
                "unit_price": f"{item.unit_price:.2f}",
            }
            for item, quantity in returnable_items(obj).items()
        ]


class ShipmentWriteSerializer(serializers.Serializer):
    carrier = serializers.CharField(max_length=100, required=False)
    service = serializers.CharField(
        max_length=100, required=False, allow_blank=True
    )
    tracking_number = serializers.CharField(
        max_length=100, required=False, allow_blank=True
    )
    status = serializers.ChoiceField(
        choices=Shipment.Status.choices, required=False
    )
    notes = serializers.CharField(
        required=False, allow_blank=True, max_length=2000
    )


class ShipmentEventWriteSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Shipment.Status.choices)
    location = serializers.CharField(
        max_length=150, required=False, allow_blank=True
    )
    note = serializers.CharField(
        max_length=255, required=False, allow_blank=True
    )


class CheckoutOptionsSerializer(serializers.Serializer):
    address_id = serializers.IntegerField()

    def validate_address_id(self, value):
        from customers.models import Address

        customer = self.context["customer"]
        if not Address.objects.filter(pk=value, customer=customer).exists():
            raise serializers.ValidationError("Address not found.")
        return value


class CheckoutQuoteSerializer(CheckoutOptionsSerializer):
    fulfillment_type = serializers.ChoiceField(
        choices=Order.FulfillmentType.choices
    )
    payment_method = serializers.ChoiceField(
        choices=Order.PaymentMethod.choices,
        default=Order.PaymentMethod.COD,
    )
    coupon_code = serializers.CharField(
        required=False, allow_blank=True, max_length=50
    )


class OrderCreateSerializer(serializers.Serializer):
    address_id = serializers.IntegerField()
    fulfillment_type = serializers.ChoiceField(
        choices=Order.FulfillmentType.choices,
        default=Order.FulfillmentType.LOCAL_DELIVERY,
    )
    payment_method = serializers.ChoiceField(
        choices=[(Order.PaymentMethod.COD, "Cash on delivery")],
        default=Order.PaymentMethod.COD,
    )
    customer_note = serializers.CharField(
        required=False, allow_blank=True, max_length=1000
    )
    coupon_code = serializers.CharField(
        required=False, allow_blank=True, max_length=50
    )
    idempotency_key = serializers.CharField(max_length=100)

    def validate_address_id(self, value):
        from customers.models import Address

        customer = self.context["customer"]
        address = Address.objects.filter(pk=value, customer=customer).first()
        if not address:
            raise serializers.ValidationError("Address not found.")
        self._address = address
        return value

    @property
    def address(self):
        return self._address


class OrderStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Order.Status.choices)
    note = serializers.CharField(
        required=False, allow_blank=True, max_length=255
    )


class AdminOrderListSerializer(serializers.ModelSerializer):
    customer_name = serializers.SerializerMethodField()
    customer_email = serializers.SerializerMethodField()
    item_count = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "number",
            "customer_name",
            "customer_email",
            "status",
            "payment_status",
            "payment_method",
            "fulfillment_type",
            "grand_total",
            "currency",
            "item_count",
            "created_at",
        ]

    def get_customer_name(self, obj):
        return (
            obj.shipping_contact_name
            or obj.customer.full_name
            or obj.customer.user.email
        )

    def get_customer_email(self, obj):
        return obj.customer.user.email

    def get_item_count(self, obj):
        return sum(item.quantity for item in obj.items.all())
