from django.contrib import admin

from .models import DeliveryZone


@admin.register(DeliveryZone)
class DeliveryZoneAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "priority",
        "is_default",
        "is_active",
        "local_delivery",
        "courier",
        "pickup",
        "local_fee",
        "courier_fee",
        "eta_min_days",
        "eta_max_days",
        "cod_available",
    )
    list_filter = ("is_active", "is_default", "local_delivery", "courier", "pickup", "cod_available")
    search_fields = ("name", "pincode_prefixes")
    ordering = ("-priority", "name")
