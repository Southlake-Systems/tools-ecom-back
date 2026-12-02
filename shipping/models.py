from decimal import Decimal

from django.db import models


class DeliveryZone(models.Model):
    """A serviceable delivery area defined by pincode prefixes.

    Zones are ordered by priority. The first active zone matching a pincode
    wins; ``is_default`` is the catch-all for the rest of India.
    """

    name = models.CharField(max_length=100, unique=True)
    pincode_prefixes = models.CharField(
        max_length=255,
        blank=True,
        help_text="Comma-separated pincode prefixes, e.g. 690,691",
    )
    priority = models.PositiveIntegerField(default=0)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    local_delivery = models.BooleanField(default=False)
    courier = models.BooleanField(default=True)
    pickup = models.BooleanField(default=True)

    local_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("0.00")
    )
    courier_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("0.00")
    )
    free_above = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Free delivery at or above this subtotal. 0 disables it.",
    )

    eta_min_days = models.PositiveIntegerField(default=3)
    eta_max_days = models.PositiveIntegerField(default=6)
    cod_available = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-priority", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["is_default"],
                condition=models.Q(is_default=True),
                name="single_default_delivery_zone",
            )
        ]

    def __str__(self):
        return self.name

    @property
    def prefixes(self):
        return [
            part.strip()
            for part in self.pincode_prefixes.split(",")
            if part.strip()
        ]

    def matches(self, pincode):
        if self.is_default:
            return True
        return any((pincode or "").startswith(prefix) for prefix in self.prefixes)
