from django.db import migrations


DEFAULTS = [
    {
        "title": "Shop by category",
        "eyebrow": "Browse the catalogue",
        "description": "Start from the job you need to do and we will take you to the right tools.",
        "section_type": "categories",
        "source": "all",
        "layout": "grid",
        "limit": 10,
        "order": 1,
        "cta_label": "All products",
        "cta_url": "/shop/all",
    },
    {
        "title": "Bestsellers this week",
        "eyebrow": "Flying off the shelves",
        "description": "The tools our customers keep coming back for.",
        "section_type": "products",
        "source": "bestsellers",
        "layout": "rail",
        "limit": 10,
        "sales_window_days": 30,
        "order": 2,
        "cta_label": "View bestsellers",
        "cta_url": "/shop/all?sort=bestsellers",
    },
    {
        "title": "New arrivals",
        "eyebrow": "Fresh stock",
        "description": "The latest machines and kits added to the catalogue.",
        "section_type": "products",
        "source": "new_arrivals",
        "layout": "rail",
        "limit": 10,
        "order": 3,
        "cta_label": "See what's new",
        "cta_url": "/shop/all?sort=newest",
    },
    {
        "title": "Deals worth acting on",
        "eyebrow": "Limited-time pricing",
        "description": "Genuine products at reduced prices while stock lasts.",
        "section_type": "products",
        "source": "deals",
        "layout": "rail",
        "limit": 10,
        "order": 4,
        "cta_label": "All deals",
        "cta_url": "/shop/all?deals=true",
    },
]


def seed_defaults(apps, schema_editor):
    HomeSection = apps.get_model("homepage", "HomeSection")

    if HomeSection.objects.exists():
        return

    HomeSection.objects.bulk_create(
        [HomeSection(is_active=True, **row) for row in DEFAULTS]
    )


def remove_defaults(apps, schema_editor):
    HomeSection = apps.get_model("homepage", "HomeSection")
    HomeSection.objects.filter(title__in=[row["title"] for row in DEFAULTS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("homepage", "0002_alter_homesection_options_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_defaults, remove_defaults),
    ]
