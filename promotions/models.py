from decimal import Decimal

from django.db import models
from django.utils import timezone

from brands.models import Brand
from customers.models import CustomerProfile
from orders.models import Order
from product.models.category import Category
from product.models.product import Product


class Coupon(models.Model):
    class DiscountType(models.TextChoices):
        PERCENTAGE = "percentage", "Percentage"
        FIXED = "fixed", "Fixed amount"

    code = models.CharField(max_length=50, unique=True)
    description = models.CharField(max_length=255, blank=True)
    discount_type = models.CharField(
        max_length=20, choices=DiscountType.choices, default=DiscountType.PERCENTAGE
    )
    value = models.DecimalField(max_digits=10, decimal_places=2)
    min_order_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    max_discount_amount = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )

    valid_from = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)

    usage_limit = models.PositiveIntegerField(null=True, blank=True)
    per_user_limit = models.PositiveIntegerField(default=1)
    used_count = models.PositiveIntegerField(default=0)

    first_order_only = models.BooleanField(default=False)
    cod_allowed = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    # Empty scopes = applies to the whole cart.
    categories = models.ManyToManyField(Category, blank=True, related_name="coupons")
    brands = models.ManyToManyField(Brand, blank=True, related_name="coupons")
    products = models.ManyToManyField(Product, blank=True, related_name="coupons")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        super().save(*args, **kwargs)

    @property
    def has_scope(self):
        return bool(
            self.categories.exists() or self.brands.exists() or self.products.exists()
        )

    def line_matches(self, line):
        product = line.product
        if not self.has_scope:
            return True
        if self.products.filter(pk=product.pk).exists():
            return True
        if self.brands.filter(pk=product.brand_id).exists():
            return True
        if product.categories.filter(pk__in=self.categories.values("pk")).exists():
            return True
        return False

    def is_valid_now(self):
        now = timezone.now()
        if not self.is_active:
            return False
        if self.valid_from and now < self.valid_from:
            return False
        if self.valid_until and now > self.valid_until:
            return False
        return True


class CouponRedemption(models.Model):
    coupon = models.ForeignKey(
        Coupon, on_delete=models.PROTECT, related_name="redemptions"
    )
    customer = models.ForeignKey(
        CustomerProfile, on_delete=models.CASCADE, related_name="coupon_redemptions"
    )
    order = models.OneToOneField(
        Order, on_delete=models.CASCADE, related_name="coupon_redemption"
    )
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.coupon.code} — {self.order.number}"
