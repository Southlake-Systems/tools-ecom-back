# products/admin.py

from django.contrib import admin
from .models import (
    Product,
    Specifications,
    Features,
    ProductPrice,
    ProductImage,
    ProductImageVariant,
    Category,
    ProductCategory,
    CatalogImportJob,
    CatalogImportRow,
    PhotoAsset,
)


class SpecificationsInline(admin.TabularInline):
    model = Specifications
    extra = 1


class FeaturesInline(admin.TabularInline):
    model = Features
    extra = 1


class ProductPriceInline(admin.StackedInline):
    model = ProductPrice
    extra = 0
    max_num = 1


class ProductImageVariantInline(admin.TabularInline):
    model = ProductImageVariant
    extra = 0


class ProductImageInline(admin.StackedInline):
    model = ProductImage
    extra = 1
    show_change_link = True


class ProductCategoryInline(admin.TabularInline):
    model = ProductCategory
    extra = 1


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "name",
        "sku",
        "supplier_code",
        "brand",
        "stock",
        "is_active",
    )

    list_filter = (
        "brand",
        "categories",
        "is_active",
    )

    search_fields = (
        "name",
        "sku",
        "supplier_code",
        "catalog_key",
        "model_number",
        "hsn_code",
        "brand__name",
    )

    readonly_fields = ()

    inlines = [
        ProductCategoryInline,
        ProductPriceInline,
        SpecificationsInline,
        FeaturesInline,
        ProductImageInline,
    ]

    fieldsets = (
        (
            "Basic Info",
            {
                "fields": (
                    "name",
                    "slug",
                    "sku",
                    "supplier_code",
                    "catalog_key",
                    "brand",
                    "description",
                    "model_number",
                    "is_active",
                )
            },
        ),
        (
            "Inventory",
            {
                "fields": (
                    "stock",
                    "low_stock_threshold",
                    "warranty",
                    "thumbnail",
                )
            },
        ),
        (
            "Tax & Shipping",
            {
                "fields": (
                    "hsn_code",
                    "gst_rate",
                    "price_includes_tax",
                    "weight_grams",
                    "length_cm",
                    "width_cm",
                    "height_cm",
                )
            },
        ),
    )


@admin.register(ProductImage)
class ProductImageAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "product",
        "is_processed",
        "created_at",
    )

    list_filter = (
        "is_processed",
    )

    search_fields = (
        "product__name",
    )

    inlines = [ProductImageVariantInline]


@admin.register(ProductImageVariant)
class ProductImageVariantAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "image",
        "quality",
    )

    list_filter = (
        "quality",
    )


@admin.register(Specifications)
class SpecificationsAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "product",
        "name",
        "spec",
    )

    search_fields = (
        "product__name",
        "name",
    )


@admin.register(Features)
class FeaturesAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "product",
        "name",
    )

    search_fields = (
        "product__name",
        "name",
    )


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "name",
        "slug",
        "is_active",
        "position",
    )

    list_filter = ("is_active",)
    prepopulated_fields = {"slug": ("name",)}
    search_fields = (
        "name",
        "slug",
    )


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "product",
        "category",
    )

    search_fields = (
        "product__name",
        "category__name",
    )


@admin.register(ProductPrice)
class ProductPriceAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "mrp",
        "selling_price",
        "discount_rate",
    )

    search_fields = (
        "product__name",
    )


@admin.register(CatalogImportJob)
class CatalogImportJobAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "original_name",
        "status",
        "product_count",
        "created_count",
        "updated_count",
        "failed_count",
        "created_at",
    )
    list_filter = ("status", "source")
    search_fields = ("original_name",)
    readonly_fields = ("stats", "brand_summary", "unmatched_brands", "errors")


@admin.register(CatalogImportRow)
class CatalogImportRowAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "item_code",
        "item_name",
        "brand",
        "status",
        "quantity",
        "rate",
        "image_matched",
    )
    list_filter = ("status", "brand", "image_matched")
    search_fields = ("item_code", "item_name", "group_key")
    raw_id_fields = ("job", "brand", "product")


@admin.register(PhotoAsset)
class PhotoAssetAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "original_name",
        "source",
        "kind",
        "status",
        "page_number",
        "assigned_product",
        "created_at",
    )
    list_filter = ("source", "kind", "status")
    search_fields = (
        "original_name",
        "brochure_name",
        "folder_hint",
        "assigned_product__name",
        "assigned_product__supplier_code",
    )
    raw_id_fields = ("assigned_product", "product_image", "created_by")