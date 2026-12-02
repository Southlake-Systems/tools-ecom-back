from django.contrib import admin

from .models import WishlistItem


@admin.register(WishlistItem)
class WishlistItemAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "product", "created_at")
    search_fields = ("customer__user__email", "product__name")
    readonly_fields = ("created_at",)
