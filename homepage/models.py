from django.db import models

from brands.models import Brand
from product.models.category import Category
from product.models.product import Product


class HomeSection(models.Model):
    """A storefront homepage block.

    Modelled on how Shopify-style themes expose home sections: staff choose
    what the block renders (products, categories or brands), where the content
    comes from (manual picks, bestsellers, new arrivals, deals, a category or a
    brand), how many items to show and how it is laid out.
    """

    class SectionType(models.TextChoices):
        PRODUCTS = "products", "Products"
        CATEGORIES = "categories", "Categories"
        BRANDS = "brands", "Brands"

    class Source(models.TextChoices):
        MANUAL = "manual", "Manual selection"
        BESTSELLERS = "bestsellers", "Bestsellers (by sales)"
        NEW_ARRIVALS = "new_arrivals", "New arrivals"
        DEALS = "deals", "Deals (discounted)"
        CATEGORY = "category", "Products in a category"
        BRAND = "brand", "Products of a brand"
        ALL = "all", "All active products"

    class Layout(models.TextChoices):
        RAIL = "rail", "Horizontal rail"
        GRID = "grid", "Grid"

    class ProductSort(models.TextChoices):
        NEWEST = "newest", "Newest first"
        BESTSELLERS = "bestsellers", "Bestselling first"
        PRICE_LOW = "price_low", "Price: low to high"
        PRICE_HIGH = "price_high", "Price: high to low"
        RATING = "rating", "Top rated"

    title = models.CharField(max_length=100)
    eyebrow = models.CharField(max_length=80, blank=True, default="")
    description = models.TextField(blank=True, default="")

    section_type = models.CharField(
        max_length=20,
        choices=SectionType.choices,
        default=SectionType.PRODUCTS,
    )
    source = models.CharField(
        max_length=20,
        choices=Source.choices,
        default=Source.MANUAL,
    )
    category = models.ForeignKey(
        Category,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="home_sections",
    )
    brand = models.ForeignKey(
        Brand,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="home_sections",
    )

    limit = models.PositiveIntegerField(default=10)
    sales_window_days = models.PositiveIntegerField(
        default=30,
        help_text="Used by the bestsellers source. 0 means all time.",
    )
    min_discount_percent = models.PositiveIntegerField(
        default=0,
        help_text="Used by the deals source.",
    )
    sort_by = models.CharField(
        max_length=20,
        choices=ProductSort.choices,
        default=ProductSort.NEWEST,
        help_text="Used when the source is a category, brand or all products.",
    )
    layout = models.CharField(
        max_length=10,
        choices=Layout.choices,
        default=Layout.RAIL,
    )

    cta_label = models.CharField(max_length=40, blank=True, default="")
    cta_url = models.CharField(max_length=255, blank=True, default="")

    order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.title} ({self.get_section_type_display()})"


class SectionProduct(models.Model):
    section = models.ForeignKey(
        HomeSection,
        on_delete=models.CASCADE,
        related_name="section_products",
    )
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        unique_together = ("section", "product")

    def __str__(self):
        return f"{self.section.title} — {self.product.name}"


class SectionCategory(models.Model):
    section = models.ForeignKey(
        HomeSection,
        on_delete=models.CASCADE,
        related_name="section_categories",
    )
    category = models.ForeignKey(Category, on_delete=models.CASCADE)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        unique_together = ("section", "category")

    def __str__(self):
        return f"{self.section.title} — {self.category.name}"


class SectionBrand(models.Model):
    section = models.ForeignKey(
        HomeSection,
        on_delete=models.CASCADE,
        related_name="section_brands",
    )
    brand = models.ForeignKey(Brand, on_delete=models.CASCADE)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        unique_together = ("section", "brand")

    def __str__(self):
        return f"{self.section.title} — {self.brand.name}"
