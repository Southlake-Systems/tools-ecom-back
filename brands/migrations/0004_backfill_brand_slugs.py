from django.db import migrations
from django.utils.text import slugify


def backfill_brand_slugs(apps, schema_editor):
    Brand = apps.get_model("brands", "Brand")

    for brand in Brand.objects.all().iterator():
        if brand.slug:
            continue
        base = slugify(brand.name)[:120] or f"brand-{brand.pk}"
        slug = base
        suffix = 1
        while Brand.objects.filter(slug=slug).exclude(pk=brand.pk).exists():
            suffix += 1
            tail = f"-{suffix}"
            slug = f"{base[: 120 - len(tail)]}{tail}"
        brand.slug = slug
        brand.save(update_fields=["slug"])


class Migration(migrations.Migration):
    dependencies = [
        ("brands", "0003_alter_brand_options_brand_is_active_brand_slug"),
    ]

    operations = [
        migrations.RunPython(backfill_brand_slugs, migrations.RunPython.noop),
    ]
