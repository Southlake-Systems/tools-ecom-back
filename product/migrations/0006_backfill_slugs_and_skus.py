from django.db import migrations
from django.utils.text import slugify


def backfill_slugs_and_skus(apps, schema_editor):
    Product = apps.get_model("product", "Product")
    Category = apps.get_model("product", "Category")

    for product in Product.objects.all().iterator():
        update_fields = []

        if not product.slug:
            base = slugify(product.name)[:280] or f"product-{product.pk}"
            slug = base
            suffix = 1
            while (
                Product.objects.filter(slug=slug)
                .exclude(pk=product.pk)
                .exists()
            ):
                suffix += 1
                tail = f"-{suffix}"
                slug = f"{base[: 280 - len(tail)]}{tail}"
            product.slug = slug
            update_fields.append("slug")

        if not product.sku:
            product.sku = f"YS-{product.pk:06d}"
            update_fields.append("sku")

        if update_fields:
            product.save(update_fields=update_fields)

    for category in Category.objects.all().iterator():
        if category.slug:
            continue
        base = slugify(category.name)[:120] or f"category-{category.pk}"
        slug = base
        suffix = 1
        while (
            Category.objects.filter(slug=slug).exclude(pk=category.pk).exists()
        ):
            suffix += 1
            tail = f"-{suffix}"
            slug = f"{base[: 120 - len(tail)]}{tail}"
        category.slug = slug
        category.save(update_fields=["slug"])


class Migration(migrations.Migration):
    dependencies = [
        ("product", "0005_alter_category_options_alter_productimage_options_and_more"),
    ]

    operations = [
        migrations.RunPython(backfill_slugs_and_skus, migrations.RunPython.noop),
    ]
