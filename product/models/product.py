import uuid

from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from brands.models import Brand


class Product(models.Model):
    name = models.CharField(max_length=300)
    brand = models.ForeignKey(Brand, on_delete=models.CASCADE, related_name="products")
    description = models.TextField(max_length=300, blank=True, default="None", null=True)
    model_number = models.CharField(max_length=200, blank=True, default="None", null=True)
    stock = models.IntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    # Commerce fields (Phase 0)
    sku = models.CharField(
        max_length=64, unique=True, null=True, blank=True, db_index=True
    )
    # Supplier / stock-report item code.  Kept separate from SKU because the
    # supplier's code is not always a valid or unique internal SKU.
    supplier_code = models.CharField(
        max_length=64, blank=True, default="", db_index=True
    )
    # Stable import identity ("code:12345" or "name:..."), used to make
    # re-importing the same supplier file idempotent.
    catalog_key = models.CharField(
        max_length=320, unique=True, null=True, blank=True, db_index=True
    )
    slug = models.SlugField(
        max_length=320, unique=True, null=True, blank=True, db_index=True
    )
    hsn_code = models.CharField(max_length=8, blank=True, default="")
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=18)
    price_includes_tax = models.BooleanField(default=True)
    weight_grams = models.PositiveIntegerField(default=0)
    length_cm = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    width_cm = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    height_cm = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True, db_index=True)
    low_stock_threshold = models.PositiveIntegerField(default=5)

    categories = models.ManyToManyField(
        "Category",
        through="ProductCategory",
        related_name="products",
        blank=True,
    )
    warranty = models.CharField(max_length=100, default="No Warranty")
    thumbnail = models.ForeignKey(
        "ProductImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:280] or f"product-{uuid.uuid4().hex[:8]}"
            slug = base
            suffix = 1
            while Product.objects.exclude(pk=self.pk).filter(slug=slug).exists():
                suffix += 1
                tail = f"-{suffix}"
                slug = f"{base[: 280 - len(tail)]}{tail}"
            self.slug = slug

        if not self.sku:
            self.sku = f"YS-{uuid.uuid4().hex[:10].upper()}"

        super().save(*args, **kwargs)

    @property
    def is_in_stock(self):
        return self.stock > 0


class Specifications(models.Model):
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="specification"
    )
    name = models.CharField(max_length=200)
    spec = models.CharField(max_length=200, default="NILL")

    def __str__(self):
        return self.name


class Features(models.Model):
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="features"
    )
    name = models.CharField(max_length=200)

    def __str__(self):
        return self.name


class ProductPrice(models.Model):
    product = models.OneToOneField(
        Product,
        on_delete=models.CASCADE,
        related_name="price",
    )
    mrp = models.DecimalField(max_digits=10, decimal_places=2)
    selling_price = models.DecimalField(max_digits=10, decimal_places=2)
    discount_rate = models.DecimalField(max_digits=5, decimal_places=2)

    def __str__(self):
        return f"{self.product.name} Price"


class ProductImage(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images",
    )
    original = models.ImageField(upload_to="products/original/", null=True, blank=True)
    alt_text = models.CharField(max_length=255, blank=True)
    position = models.PositiveIntegerField(default=0)
    is_primary = models.BooleanField(default=False)
    is_processed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, null=True)

    class Meta:
        ordering = ["position", "id"]


class ProductImageVariant(models.Model):
    QUALITY_CHOICES = [
        ("LOW", "low"),
        ("MID", "mid"),
        ("HIGH", "high"),
    ]

    image = models.ForeignKey(
        ProductImage,
        on_delete=models.CASCADE,
        related_name="variants",
    )

    file = models.ImageField(
        upload_to="products/variants/",
    )

    jpg_file = models.ImageField(
        upload_to="products/variants_jpg/",
        null=True,
        blank=True,
    )

    quality = models.CharField(
        max_length=10,
        choices=QUALITY_CHOICES,
    )


class RelatedProduct(models.Model):
    """Staff-curated related products for a product page.

    The list is ordered. Products without manual picks fall back to the
    recommendation service in ``product/related.py``.
    """

    source = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="manual_related_links",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="related_to_links",
    )
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        unique_together = ("source", "product")

    def __str__(self):
        return f"{self.source.name} → {self.product.name}"
