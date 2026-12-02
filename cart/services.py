from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from orders.services import available_stock
from product.models.product import Product

TWOPLACES = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


@dataclass
class CartLine:
    item: object
    product: Product
    quantity: int
    unit_price: Decimal
    tax_rate: Decimal
    price_includes_tax: bool
    tax_amount: Decimal
    line_total: Decimal
    available: int
    is_available: bool
    issue: str | None = None


def build_cart(cart):
    """Return a priced, stock-checked view of a cart."""
    items = (
        cart.items.select_related("product", "product__price", "product__brand")
        .prefetch_related("product__images__variants")
        .order_by("created_at")
    )

    lines = []
    subtotal = Decimal("0.00")
    tax_total = Decimal("0.00")
    tax_payable = Decimal("0.00")
    issues = []

    for item in items:
        product = item.product
        price = getattr(product, "price", None)
        issue = None

        if not product.is_active:
            issue = "This product is no longer available."
        elif price is None:
            issue = "This product has no price configured."

        if price is None:
            unit_price = Decimal("0.00")
            tax_rate = Decimal("0.00")
            tax_amount = Decimal("0.00")
            line_total = Decimal("0.00")
        else:
            unit_price = money(price.selling_price)
            tax_rate = Decimal(product.gst_rate or 0)
            if product.price_includes_tax:
                unit_tax = money(
                    unit_price - (unit_price / (1 + tax_rate / 100))
                )
            else:
                unit_tax = money(unit_price * tax_rate / 100)
                tax_payable += money(unit_tax * item.quantity)

            tax_amount = money(unit_tax * item.quantity)
            line_total = money(unit_price * item.quantity)

        available = available_stock(product)
        if issue is None and item.quantity > available:
            issue = f"Only {available} left in stock."
            issues.append(issue)

        if issue and issue not in issues:
            issues.append(issue)

        subtotal += line_total
        tax_total += tax_amount

        lines.append(
            CartLine(
                item=item,
                product=product,
                quantity=item.quantity,
                unit_price=unit_price,
                tax_rate=tax_rate,
                price_includes_tax=product.price_includes_tax,
                tax_amount=tax_amount,
                line_total=line_total,
                available=available,
                is_available=issue is None,
                issue=issue,
            )
        )

    return {
        "lines": lines,
        "item_count": sum(line.quantity for line in lines),
        "subtotal": money(subtotal),
        "tax_total": money(tax_total),
        "tax_payable": money(tax_payable),
        "grand_total": money(subtotal + tax_payable),
        "issues": issues,
    }
