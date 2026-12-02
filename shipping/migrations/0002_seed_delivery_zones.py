from decimal import Decimal

from django.db import migrations


def seed_zones(apps, schema_editor):
    DeliveryZone = apps.get_model("shipping", "DeliveryZone")

    zones = [
        {
            "name": "Local delivery — Kollam",
            "pincode_prefixes": "690,691",
            "priority": 100,
            "is_default": False,
            "local_delivery": True,
            "courier": True,
            "pickup": True,
            "local_fee": Decimal("50.00"),
            "courier_fee": Decimal("120.00"),
            "free_above": Decimal("2000.00"),
            "eta_min_days": 1,
            "eta_max_days": 2,
            "cod_available": True,
        },
        {
            "name": "Kerala",
            "pincode_prefixes": "67,68,69",
            "priority": 50,
            "is_default": False,
            "local_delivery": False,
            "courier": True,
            "pickup": True,
            "local_fee": Decimal("0.00"),
            "courier_fee": Decimal("120.00"),
            "free_above": Decimal("3000.00"),
            "eta_min_days": 3,
            "eta_max_days": 5,
            "cod_available": True,
        },
        {
            "name": "Rest of India",
            "pincode_prefixes": "",
            "priority": 0,
            "is_default": True,
            "local_delivery": False,
            "courier": True,
            "pickup": True,
            "local_fee": Decimal("0.00"),
            "courier_fee": Decimal("180.00"),
            "free_above": Decimal("5000.00"),
            "eta_min_days": 5,
            "eta_max_days": 7,
            "cod_available": True,
        },
    ]

    for zone in zones:
        DeliveryZone.objects.update_or_create(
            name=zone["name"], defaults=zone
        )


class Migration(migrations.Migration):

    dependencies = [
        ("shipping", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_zones, migrations.RunPython.noop),
    ]
