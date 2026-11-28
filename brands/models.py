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
