from django.contrib import admin

from .models import Address, CustomerProfile


class AddressInline(admin.StackedInline):
    model = Address
    extra = 0


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ("id", "full_name", "email", "phone", "created_at")
    search_fields = ("user__email", "user__username", "full_name", "phone")
    readonly_fields = ("created_at", "updated_at")
    inlines = [AddressInline]


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "contact_name",
        "city",
        "pincode",
        "customer",
        "is_default",
    )
    list_filter = ("state", "is_default")
    search_fields = ("contact_name", "phone", "city", "pincode", "customer__user__email")
