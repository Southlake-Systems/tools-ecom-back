from django.contrib import admin

from .models import HomeSection, SectionBrand, SectionCategory, SectionProduct


class SectionProductInline(admin.TabularInline):
    model = SectionProduct
    extra = 0
    autocomplete_fields = ["product"]
    ordering = ["position", "id"]


class SectionCategoryInline(admin.TabularInline):
    model = SectionCategory
    extra = 0
    autocomplete_fields = ["category"]
    ordering = ["position", "id"]


class SectionBrandInline(admin.TabularInline):
    model = SectionBrand
    extra = 0
    autocomplete_fields = ["brand"]
    ordering = ["position", "id"]


@admin.register(HomeSection)
class HomeSectionAdmin(admin.ModelAdmin):
    list_display = [
        "title",
        "section_type",
        "source",
        "layout",
        "limit",
        "order",
        "is_active",
    ]
    list_editable = ["order", "is_active"]
    list_filter = ["section_type", "source", "is_active"]
    ordering = ["order", "id"]
    search_fields = ["title", "eyebrow"]
    inlines = [
        SectionProductInline,
        SectionCategoryInline,
        SectionBrandInline,
    ]
    fieldsets = (
        (
            "Content",
            {
                "fields": (
                    "title",
                    "eyebrow",
                    "description",
                    "cta_label",
                    "cta_url",
                )
            },
        ),
        (
            "Where the content comes from",
            {
                "fields": (
                    "section_type",
                    "source",
                    "category",
                    "brand",
                    "limit",
                    "sort_by",
                    "sales_window_days",
                    "min_discount_percent",
                )
            },
        ),
        ("Display", {"fields": ("layout", "order", "is_active")}),
    )


@admin.register(SectionProduct)
class SectionProductAdmin(admin.ModelAdmin):
    list_display = ["section", "product", "position"]
    list_filter = ["section"]
    autocomplete_fields = ["product"]


@admin.register(SectionCategory)
class SectionCategoryAdmin(admin.ModelAdmin):
    list_display = ["section", "category", "position"]
    list_filter = ["section"]
    autocomplete_fields = ["category"]


@admin.register(SectionBrand)
class SectionBrandAdmin(admin.ModelAdmin):
    list_display = ["section", "brand", "position"]
    list_filter = ["section"]
    autocomplete_fields = ["brand"]
