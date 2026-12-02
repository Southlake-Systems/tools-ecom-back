from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import F

from orders.models import Order

from .models import Coupon, CouponRedemption

TWOPLACES = Decimal("0.01")
COD = Order.PaymentMethod.COD


class CouponError(Exception):
    """Raised when a coupon cannot be applied."""


@dataclass
class CouponResult:
    coupon: Coupon
    discount_total: Decimal
    description: str


def money(value):
    return Decimal(value or 0).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _eligible_subtotal(coupon, lines):
    if not coupon.has_scope:
        return sum((line.line_total for line in lines), Decimal("0.00"))
    return sum(
        (line.line_total for line in lines if coupon.line_matches(line)),
        Decimal("0.00"),
    )


def validate_coupon(code, customer, lines, payment_method=COD):
    code = (code or "").strip().upper()
    if not code:
        raise CouponError("Enter a coupon code.")

    coupon = Coupon.objects.filter(code__iexact=code).first()
    if not coupon:
        raise CouponError("Coupon not found.")
    if not coupon.is_valid_now():
        raise CouponError("This coupon is not active right now.")

    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        raise CouponError("This coupon has reached its usage limit.")

    used_by_customer = CouponRedemption.objects.filter(
        coupon=coupon, customer=customer
    ).count()
    if used_by_customer >= coupon.per_user_limit:
        raise CouponError("You have already used this coupon.")

    if coupon.first_order_only and customer.orders.exclude(
        status=Order.Status.CANCELLED
    ).exists():
        raise CouponError("This coupon is valid on your first order only.")

    if not coupon.cod_allowed and payment_method == COD:
        raise CouponError("This coupon cannot be used with cash on delivery.")

    subtotal = sum((line.line_total for line in lines), Decimal("0.00"))
    if subtotal < coupon.min_order_amount:
        raise CouponError(
            f"Add items worth INR {coupon.min_order_amount:.2f} to use this coupon."
        )

    eligible = _eligible_subtotal(coupon, lines)
    if eligible <= 0:
        raise CouponError("This coupon does not apply to the items in your cart.")

    if coupon.discount_type == Coupon.DiscountType.PERCENTAGE:
        discount = eligible * Decimal(coupon.value) / Decimal("100")
    else:
        discount = min(Decimal(coupon.value), eligible)

    if coupon.max_discount_amount:
        discount = min(discount, Decimal(coupon.max_discount_amount))

    discount = money(discount)
    if discount <= 0:
        raise CouponError("This coupon does not produce a discount.")

    return CouponResult(
        coupon=coupon,
        discount_total=discount,
        description=coupon.description or f"{coupon.code} applied",
    )


@transaction.atomic
def redeem_coupon(coupon, customer, order, discount_total):
    locked = Coupon.objects.select_for_update().get(pk=coupon.pk)
    if locked.usage_limit is not None and locked.used_count >= locked.usage_limit:
        raise CouponError("This coupon has reached its usage limit.")

    redemption, created = CouponRedemption.objects.get_or_create(
        order=order,
        defaults={
            "coupon": locked,
            "customer": customer,
            "discount_amount": money(discount_total),
        },
    )
    if created:
        Coupon.objects.filter(pk=locked.pk).update(used_count=F("used_count") + 1)
    return redemption
