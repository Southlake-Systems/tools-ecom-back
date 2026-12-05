from django.contrib import admin

from .models import Brand, BrandAlias


class BrandAliasInline(admin.TabularInline):
    model = BrandAlias
    extra = 1
    fields = ("alias",)


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "show_on_shop", "is_processed", "favourite")
    list_filter = ("is_active", "show_on_shop", "is_processed", "favourite")
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("name",)
    inlines = [BrandAliasInline]


@admin.register(BrandAlias)
class BrandAliasAdmin(admin.ModelAdmin):
    list_display = ("alias", "brand", "normalized")
    list_filter = ("brand",)
    search_fields = ("alias", "normalized", "brand__name")
