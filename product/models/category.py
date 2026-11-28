from django.db import models
from django.utils.text import slugify


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=140, unique=True, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:120] or "category"
            slug = base
            suffix = 1
            while Category.objects.exclude(pk=self.pk).filter(slug=slug).exists():
                suffix += 1
                tail = f"-{suffix}"
                slug = f"{base[: 120 - len(tail)]}{tail}"
            self.slug = slug
        super().save(*args, **kwargs)


class ProductCategory(models.Model):
    product = models.ForeignKey(
        "Product",
        on_delete=models.CASCADE,
        related_name="product_categories",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.CASCADE,
        related_name="product_categories",
    )

    class Meta:
        unique_together = ("product", "category")

    def __str__(self):
        return f"{self.product.name} - {self.category.name}"
