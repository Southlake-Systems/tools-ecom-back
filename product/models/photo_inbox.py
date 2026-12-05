from django.conf import settings
from django.db import models


class PhotoAsset(models.Model):
    """A photo waiting to be attached to a product.

    Photos can come from a ZIP/folder upload, a phone/manual upload, or a
    brochure PDF.  Filenames are *not* treated as the source of truth; they are
    only one matching hint.  Staff assign assets from the Photo Inbox.
    """

    class Source(models.TextChoices):
        ZIP = "zip", "ZIP / folder upload"
        MANUAL = "manual", "Manual upload"
        BROCHURE = "brochure", "Brochure PDF"

    class Kind(models.TextChoices):
        IMAGE = "image", "Product image"
        PAGE = "page", "Brochure page"

    class Status(models.TextChoices):
        UNASSIGNED = "unassigned", "Unassigned"
        SUGGESTED = "suggested", "Suggested match"
        ASSIGNED = "assigned", "Assigned"
        IGNORED = "ignored", "Ignored"

    file = models.ImageField(upload_to="photo_inbox/%Y/%m/")
    thumbnail = models.ImageField(
        upload_to="photo_inbox/thumbs/%Y/%m/", null=True, blank=True
    )
    original_name = models.CharField(max_length=255)
    source = models.CharField(max_length=20, choices=Source.choices)
    kind = models.CharField(
        max_length=10, choices=Kind.choices, default=Kind.IMAGE
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.UNASSIGNED, db_index=True
    )

    brochure_name = models.CharField(max_length=255, blank=True, default="")
    page_number = models.PositiveIntegerField(null=True, blank=True)
    page_text = models.TextField(blank=True, default="")
    caption_text = models.TextField(
        blank=True,
        default="",
        help_text="Text found next to this image in a brochure (better match hint).",
    )
    folder_hint = models.CharField(max_length=120, blank=True, default="")
    position = models.PositiveIntegerField(default=0)

    suggested_products = models.JSONField(default=list, blank=True)
    assigned_product = models.ForeignKey(
        "product.Product",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="inbox_assets",
    )
    product_image = models.ForeignKey(
        "product.ProductImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="inbox_asset",
    )
    assigned_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="photo_assets",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "position", "id"]
        indexes = [
            models.Index(fields=["status", "source"]),
            models.Index(fields=["assigned_product"]),
        ]

    def __str__(self):
        return f"{self.original_name} ({self.status})"
