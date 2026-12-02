from django.contrib import admin

from .models import Coupon, CouponRedemption


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "discount_type",
        "value",
        "min_order_amount",
        "used_count",
        "usage_limit",
        "is_active",
        "valid_until",
    )
    list_filter = ("is_active", "discount_type", "first_order_only", "cod_allowed")
    search_fields = ("code", "description")
    filter_horizontal = ("categories", "brands", "products")
    readonly_fields = ("used_count", "created_at", "updated_at")


@admin.register(CouponRedemption)
class CouponRedemptionAdmin(admin.ModelAdmin):
    list_display = ("coupon", "customer", "order", "discount_amount", "created_at")
    search_fields = ("coupon__code", "order__number", "customer__user__email")
    readonly_fields = ("created_at",)
