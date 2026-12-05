from django.conf import settings
from django.db import models


class CatalogImportJob(models.Model):
    """A staged supplier catalogue upload.

    The raw file is parsed into :class:`CatalogImportRow` records first.  Staff
    can review/adjust brands and images before committing anything to the live
    ``Product`` table.  This makes a 15k-row supplier report safe to re-run.
    """

    class Status(models.TextChoices):
        PARSING = "parsing", "Parsing"
        PREVIEW = "preview_ready", "Preview ready"
        COMMITTING = "committing", "Committing"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    class Source(models.TextChoices):
        SUPPLIER_STOCK = "supplier_stock", "Supplier stock report"
        GENERIC = "generic", "Generic sheet"

    file = models.FileField(upload_to="catalog_imports/%Y/%m/")
    image_zip = models.FileField(
        upload_to="catalog_import_images/%Y/%m/", null=True, blank=True
    )
    original_name = models.CharField(max_length=255)
    source = models.CharField(
        max_length=30, choices=Source.choices, default=Source.SUPPLIER_STOCK
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PARSING
    )

    # Row counts.  "rows" are physical spreadsheet rows, "products" are the
    # de-duplicated groups that will become Product records.
    total_rows = models.PositiveIntegerField(default=0)
    valid_rows = models.PositiveIntegerField(default=0)
    skipped_rows = models.PositiveIntegerField(default=0)
    product_count = models.PositiveIntegerField(default=0)
    duplicate_rows = models.PositiveIntegerField(default=0)
    branded_count = models.PositiveIntegerField(default=0)
    unbranded_count = models.PositiveIntegerField(default=0)
    missing_price_count = models.PositiveIntegerField(default=0)

    # Image pack results.
    images_total = models.PositiveIntegerField(default=0)
    images_matched = models.PositiveIntegerField(default=0)
    image_rows_matched = models.PositiveIntegerField(default=0)
    image_rows_unmatched = models.PositiveIntegerField(default=0)

    # Commit results.
    products_processed = models.PositiveIntegerField(default=0)
    created_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    images_attached = models.PositiveIntegerField(default=0)

    stats = models.JSONField(default=dict, blank=True)
    brand_summary = models.JSONField(default=list, blank=True)
    unmatched_brands = models.JSONField(default=list, blank=True)
    unmatched_images = models.JSONField(default=list, blank=True)
    errors = models.JSONField(default=list, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="catalog_imports",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Catalog import #{self.pk} — {self.status} ({self.original_name})"


class CatalogImportRow(models.Model):
    """One de-duplicated product extracted from a supplier report."""

    class Status(models.TextChoices):
        READY = "ready", "Ready"
        UNBRANDED = "unbranded", "Brand needed"
        NO_PRICE = "no_price", "No price"
        ERROR = "error", "Error"
        IGNORED = "ignored", "Ignored"

    job = models.ForeignKey(
        CatalogImportJob, on_delete=models.CASCADE, related_name="rows"
    )
    row_number = models.PositiveIntegerField(
        help_text="First spreadsheet row this product was seen on."
    )
    row_numbers = models.JSONField(
        default=list, blank=True, help_text="All spreadsheet rows merged into this product."
    )

    item_code = models.CharField(max_length=120, blank=True, default="")
    item_name = models.CharField(max_length=300)
    group_key = models.CharField(max_length=320, db_index=True)
    source_rows = models.PositiveIntegerField(default=1)

    quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    rate = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    rate_min = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    rate_max = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    rate_values = models.JSONField(default=list, blank=True)

    brand = models.ForeignKey(
        "brands.Brand",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="catalog_import_rows",
    )
    brand_name = models.CharField(max_length=120, blank=True, default="")
    brand_alias = models.CharField(max_length=120, blank=True, default="")
    brand_candidate = models.CharField(max_length=120, blank=True, default="")
    brand_confidence = models.DecimalField(
        max_digits=3, decimal_places=2, default=0
    )
    brand_source = models.CharField(max_length=20, blank=True, default="")

    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.READY, db_index=True
    )
    issues = models.JSONField(default=list, blank=True)

    image_names = models.JSONField(default=list, blank=True)
    image_matched = models.BooleanField(default=False)

    product = models.ForeignKey(
        "product.Product",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="catalog_import_rows",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["row_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["job", "group_key"], name="uniq_catalog_row_group"
            )
        ]

    def __str__(self):
        return f"{self.item_code or '-'} {self.item_name[:50]}"
