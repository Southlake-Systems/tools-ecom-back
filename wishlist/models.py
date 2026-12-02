from django.db import models

from customers.models import CustomerProfile
from product.models.product import Product


class WishlistItem(models.Model):
    customer = models.ForeignKey(
        CustomerProfile,
        on_delete=models.CASCADE,
        related_name="wishlist_items",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="wishlist_items",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        unique_together = ("customer", "product")

    def __str__(self):
        return f"{self.customer} — {self.product.name}"
