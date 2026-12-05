import re

from django.db import models
from django.utils.text import slugify


class Brand(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=140, unique=True, null=True, blank=True)
    image_original = models.ImageField(upload_to="brands/original/", null=True, blank=True)
    image_medium = models.ImageField(upload_to="brands/medium/", null=True, blank=True)
    image_thumbnail = models.ImageField(upload_to="brands/thumbnail/", null=True, blank=True)
    is_processed = models.BooleanField(default=False)
    favourite = models.BooleanField(default=False)
    show_on_shop = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    description = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:120] or "brand"
            slug = base
            suffix = 1
            while Brand.objects.exclude(pk=self.pk).filter(slug=slug).exists():
                suffix += 1
                tail = f"-{suffix}"
                slug = f"{base[: 120 - len(tail)]}{tail}"
            self.slug = slug
        super().save(*args, **kwargs)


def normalize_brand_alias(value: str) -> str:
    """Case/punctuation-insensitive key used to match brands in item names."""
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


class BrandAlias(models.Model):
    """Alternative spelling of a brand found in supplier item names.

    Staff can map an unknown prefix (e.g. ``HIKOKI``) once in the import
    review screen; the saved alias is then matched automatically on every
    future import.
    """

    brand = models.ForeignKey(
        Brand, on_delete=models.CASCADE, related_name="aliases"
    )
    alias = models.CharField(max_length=120)
    normalized = models.CharField(max_length=120, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["alias"]
        verbose_name_plural = "brand aliases"

    def __str__(self):
        return f"{self.alias} → {self.brand.name}"

    def save(self, *args, **kwargs):
        self.normalized = normalize_brand_alias(self.alias)
        super().save(*args, **kwargs)
