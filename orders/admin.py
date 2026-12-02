from django.contrib import admin

from .models import (
    Order,
    OrderItem,
    OrderStatusEvent,
    Payment,
    ReturnItem,
    ReturnRequest,
    Shipment,
    ShipmentEvent,
    StockMovement,
    StockReservation,
)


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = (
        "product",
        "product_name",
        "sku",
        "hsn_code",
        "mrp",
        "unit_price",
        "quantity",
        "tax_rate",
        "tax_amount",
        "line_total",
    )
    can_delete = False


class OrderStatusEventInline(admin.TabularInline):
    model = OrderStatusEvent
    extra = 0
    readonly_fields = ("from_status", "to_status", "note", "actor", "created_at")
    can_delete = False


class ShipmentInline(admin.StackedInline):
    model = Shipment
    extra = 0
    max_num = 1
    readonly_fields = ("created_at", "updated_at")


class ShipmentEventInline(admin.TabularInline):
    model = ShipmentEvent
    extra = 0
    readonly_fields = ("created_at",)


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    readonly_fields = (
        "gateway",
        "gateway_order_id",
        "gateway_payment_id",
        "amount",
        "status",
        "method",
        "created_at",
    )


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "customer",
        "status",
        "payment_status",
        "payment_method",
        "grand_total",
        "created_at",
    )
    list_filter = (
        "status",
        "payment_status",
        "payment_method",
        "fulfillment_type",
        "created_at",
    )
    search_fields = (
        "number",
        "email",
        "phone",
        "shipping_contact_name",
        "shipping_pincode",
    )
    readonly_fields = (
        "number",
        "placed_at",
        "confirmed_at",
        "cancelled_at",
        "delivered_at",
        "created_at",
        "updated_at",
        "subtotal",
        "tax_total",
        "grand_total",
    )
    inlines = [
        OrderItemInline,
        PaymentInline,
        ShipmentInline,
        OrderStatusEventInline,
    ]
    date_hierarchy = "created_at"


@admin.register(StockReservation)
class StockReservationAdmin(admin.ModelAdmin):
    list_display = ("order", "product", "quantity", "status", "expires_at")
    list_filter = ("status",)
    search_fields = ("order__number", "product__name")


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "delta",
        "reason",
        "reference_type",
        "reference_id",
        "quantity_after",
        "created_at",
    )
    list_filter = ("reason", "created_at")
    search_fields = ("product__name", "reference_id", "note")
    readonly_fields = ("created_at",)


class ReturnItemInline(admin.TabularInline):
    model = ReturnItem
    extra = 0


@admin.register(ReturnRequest)
class ReturnRequestAdmin(admin.ModelAdmin):
    list_display = (
        "order",
        "customer",
        "status",
        "refund_amount",
        "requested_at",
        "resolved_at",
    )
    list_filter = ("status", "requested_at")
    search_fields = ("order__number", "customer__user__email", "reason")
    readonly_fields = ("requested_at", "created_at", "updated_at")
    inlines = [ReturnItemInline]


@admin.register(ReturnItem)
class ReturnItemAdmin(admin.ModelAdmin):
    list_display = ("return_request", "order_item", "quantity")
    search_fields = ("return_request__order__number", "order_item__product_name")


@admin.register(Shipment)
class ShipmentAdmin(admin.ModelAdmin):
    list_display = (
        "order",
        "carrier",
        "tracking_number",
        "status",
        "shipped_at",
        "delivered_at",
    )
    list_filter = ("status", "carrier")
    search_fields = ("order__number", "tracking_number", "carrier")
    inlines = [ShipmentEventInline]


@admin.register(ShipmentEvent)
class ShipmentEventAdmin(admin.ModelAdmin):
    list_display = ("shipment", "status", "location", "created_at")
    list_filter = ("status",)
    search_fields = ("shipment__order__number", "shipment__tracking_number")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "order",
        "gateway",
        "amount",
        "status",
        "method",
        "created_at",
    )
    list_filter = ("gateway", "status", "method")
    search_fields = ("order__number", "gateway_order_id", "gateway_payment_id")
    readonly_fields = ("created_at", "updated_at", "raw_response")
