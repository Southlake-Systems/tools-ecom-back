from django.contrib import admin

from .models import Review


@admin.action(description="Approve selected reviews")
def approve_reviews(modeladmin, request, queryset):
    queryset.update(is_approved=True)


@admin.action(description="Unapprove selected reviews")
def unapprove_reviews(modeladmin, request, queryset):
    queryset.update(is_approved=False)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "customer",
        "rating",
        "is_approved",
        "created_at",
    )
    list_filter = ("is_approved", "rating")
    search_fields = ("product__name", "customer__user__email", "title", "body")
    readonly_fields = ("created_at", "updated_at")
    actions = [approve_reviews, unapprove_reviews]
