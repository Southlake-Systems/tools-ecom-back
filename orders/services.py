from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from customers.models import Address
from product.models.product import Product

from .models import (
    Order,
    OrderItem,
    OrderStatusEvent,
    StockMovement,
    StockReservation,
)

TWOPLACES = Decimal("0.01")
DEFAULT_RESERVATION_MINUTES = 30


class InsufficientStock(Exception):
    """Raised when a product cannot cover the requested quantity."""


class InvalidOrderState(Exception):
    """Raised when an order transition is not allowed."""


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _held_quantity(product_id, at=None, exclude_order=None):
    at = at or timezone.now()
    qs = StockReservation.objects.filter(
        product_id=product_id,
        status=StockReservation.Status.HELD,
        expires_at__gt=at,
    )
    if exclude_order is not None:
        qs = qs.exclude(order=exclude_order)
    return qs.aggregate(total=Sum("quantity"))["total"] or 0


def available_stock(product, at=None):
    return max(product.stock - _held_quantity(product.pk, at=at), 0)


def _normalise_items(items):
    quantities = {}
    for item in items:
        product_id = int(item["product_id"])
        quantity = int(item["quantity"])
        if quantity <= 0:
            raise ValueError("Quantity must be greater than zero.")
        quantities[product_id] = quantities.get(product_id, 0) + quantity
    if not quantities:
        raise ValueError("An order needs at least one item.")
    return quantities


def _lock_products(product_ids):
    products = {
        product.pk: product
        for product in Product.objects.select_for_update().filter(
            pk__in=product_ids
        )
    }
    missing = set(product_ids) - set(products)
    if missing:
        raise ValueError(f"Unknown product ids: {sorted(missing)}")
    return products


@transaction.atomic
def reserve_stock(order, items, ttl_minutes=DEFAULT_RESERVATION_MINUTES):
    """Hold stock for an order without decrementing ``Product.stock`` yet.

    Held quantities are counted as unavailable by :func:`available_stock`.
    The order must later call :func:`commit_stock` (payment captured) or
    :func:`release_stock` (cancelled / expired).
    """
    quantities = _normalise_items(items)
    products = _lock_products(quantities.keys())
    now = timezone.now()
    expires_at = now + timedelta(minutes=ttl_minutes)
    reservations = []
    errors = []

    for product_id, quantity in quantities.items():
        product = products[product_id]
        if not product.is_active:
            errors.append(f"{product.name} is no longer available.")
            continue

        held = _held_quantity(product_id, at=now, exclude_order=order)
        available = product.stock - held
        if quantity > available:
            errors.append(
                f"{product.name}: only {max(available, 0)} available "
                f"({quantity} requested)."
            )
            continue

        reservations.append(
            StockReservation(
                order=order,
                product=product,
                quantity=quantity,
                expires_at=expires_at,
            )
        )

    if errors:
        raise InsufficientStock(" ".join(errors))

    StockReservation.objects.bulk_create(reservations)
    return reservations


@transaction.atomic
def commit_stock(order):
    """Convert held reservations into an actual stock decrement."""
    reservations = list(
        StockReservation.objects.select_for_update().filter(
            order=order, status=StockReservation.Status.HELD
        )
    )
    if not reservations:
        return []

    products = _lock_products([r.product_id for r in reservations])
    movements = []

    for reservation in reservations:
        product = products[reservation.product_id]
        if product.stock < reservation.quantity:
            raise InsufficientStock(
                f"{product.name}: stock changed while the order was open."
            )

        Product.objects.filter(pk=product.pk).update(
            stock=F("stock") - reservation.quantity
        )
        product.refresh_from_db(fields=["stock"])

        movements.append(
            StockMovement(
                product=product,
                delta=-reservation.quantity,
                reason=StockMovement.Reason.SALE,
                reference_type="order",
                reference_id=order.number,
                quantity_after=product.stock,
            )
        )
        reservation.status = StockReservation.Status.COMMITTED

    StockReservation.objects.bulk_update(reservations, ["status"])
    StockMovement.objects.bulk_create(movements)
    return movements


@transaction.atomic
def release_stock(order):
    """Release reservations that were never committed."""
    return StockReservation.objects.filter(
        order=order, status=StockReservation.Status.HELD
    ).update(status=StockReservation.Status.RELEASED)


@transaction.atomic
def restock_order(order, reason=StockMovement.Reason.CANCELLATION, actor=None):
    """Put committed stock back after a cancellation or return."""
    reservations = list(
        StockReservation.objects.select_for_update().filter(
            order=order, status=StockReservation.Status.COMMITTED
        )
    )
    if not reservations:
        return []

    products = _lock_products([r.product_id for r in reservations])
    movements = []

    for reservation in reservations:
        Product.objects.filter(pk=reservation.product_id).update(
            stock=F("stock") + reservation.quantity
        )
        product = products[reservation.product_id]
        product.refresh_from_db(fields=["stock"])

        movements.append(
            StockMovement(
                product=product,
                delta=reservation.quantity,
                reason=reason,
                reference_type="order",
                reference_id=order.number,
                quantity_after=product.stock,
                created_by=actor,
            )
        )
        reservation.status = StockReservation.Status.RELEASED

    StockReservation.objects.bulk_update(reservations, ["status"])
    StockMovement.objects.bulk_create(movements)
    return movements


@transaction.atomic
def expire_reservations(now=None):
    now = now or timezone.now()
    return StockReservation.objects.filter(
        status=StockReservation.Status.HELD, expires_at__lte=now
    ).update(status=StockReservation.Status.EXPIRED)


def _snapshot(address: Address):
    return address.as_snapshot()


@transaction.atomic
def create_order(
    *,
    customer,
    items,
    shipping_address,
    payment_method=Order.PaymentMethod.COD,
    fulfillment_type=Order.FulfillmentType.LOCAL_DELIVERY,
    shipping_total=0,
    cod_fee=0,
    discount_total=0,
    coupon_code="",
    customer_note="",
    idempotency_key=None,
    actor=None,
):
    """Create an order, snapshot its items, and hold its stock.

    Phase 0 intentionally excludes coupons, shipping-rate calculation and
    payment capture. The service is transaction-safe and idempotent so the
    Phase 1 checkout endpoint can call it directly.
    """
    if idempotency_key:
        existing = Order.objects.filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing

    quantities = _normalise_items(items)
    products = _lock_products(quantities.keys())

    snapshot = (
        shipping_address.as_snapshot()
        if isinstance(shipping_address, Address)
        else dict(shipping_address)
    )

    line_rows = []
    subtotal = Decimal("0.00")
    tax_total = Decimal("0.00")
    tax_payable = Decimal("0.00")

    for product_id, quantity in quantities.items():
        product = products[product_id]
        if not product.is_active:
            raise ValueError(f"{product.name} is not available.")

        price = getattr(product, "price", None)
        if price is None:
            raise ValueError(f"{product.name} has no price configured.")

        unit_price = money(price.selling_price)
        tax_rate = Decimal(product.gst_rate or 0)
        if product.price_includes_tax:
            unit_tax = money(unit_price - (unit_price / (1 + tax_rate / 100)))
        else:
            unit_tax = money(unit_price * tax_rate / 100)
            tax_payable += money(unit_tax * quantity)

        line_total = money(unit_price * quantity)
        subtotal += line_total
        tax_total += money(unit_tax * quantity)

        image = product.images.first()
        image_url = ""
        if image:
            variant = image.variants.filter(quality="MID").first()
            if variant and variant.file:
                image_url = variant.file.url
            elif image.original:
                image_url = image.original.url

        line_rows.append(
            OrderItem(
                product=product,
                product_name=product.name,
                sku=product.sku or "",
                hsn_code=product.hsn_code,
                image_url=image_url,
                mrp=money(price.mrp),
                unit_price=unit_price,
                quantity=quantity,
                tax_rate=tax_rate,
                price_includes_tax=product.price_includes_tax,
                tax_amount=money(unit_tax * quantity),
                line_total=line_total,
            )
        )

    shipping_total = money(shipping_total)
    cod_fee = money(cod_fee)
    discount_total = money(discount_total)
    grand_total = money(
        subtotal + tax_payable + shipping_total + cod_fee - discount_total
    )

    if payment_method == Order.PaymentMethod.COD:
        status = Order.Status.PROCESSING
        payment_status = Order.PaymentStatus.COD_PENDING
    else:
        status = Order.Status.PENDING_PAYMENT
        payment_status = Order.PaymentStatus.PENDING

    order = Order.objects.create(
        customer=customer,
        email=customer.user.email,
        phone=snapshot.get("phone", ""),
        status=status,
        payment_status=payment_status,
        payment_method=payment_method,
        fulfillment_type=fulfillment_type,
        shipping_contact_name=snapshot["contact_name"],
        shipping_phone=snapshot["phone"],
        shipping_line1=snapshot["line1"],
        shipping_line2=snapshot.get("line2", ""),
        shipping_landmark=snapshot.get("landmark", ""),
        shipping_city=snapshot["city"],
        shipping_state=snapshot["state"],
        shipping_pincode=snapshot["pincode"],
        shipping_country=snapshot.get("country", "India"),
        subtotal=subtotal,
        discount_total=discount_total,
        tax_total=tax_total,
        shipping_total=shipping_total,
        cod_fee=cod_fee,
        grand_total=grand_total,
        coupon_code=coupon_code,
        customer_note=customer_note,
        idempotency_key=idempotency_key,
    )

    for row in line_rows:
        row.order = order
    OrderItem.objects.bulk_create(line_rows)

    OrderStatusEvent.objects.create(
        order=order,
        from_status="",
        to_status=status,
        note="Order placed",
        actor=actor,
    )

    reserve_stock(order, items)
    return order


@transaction.atomic
def mark_paid(order, actor=None, note="Payment captured"):
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.payment_status == Order.PaymentStatus.PAID:
        return order
    if order.status == Order.Status.CANCELLED:
        raise InvalidOrderState(f"Order {order.number} is cancelled.")

    previous = order.status
    commit_stock(order)
    order.payment_status = Order.PaymentStatus.PAID
    order.status = Order.Status.PAID
    order.confirmed_at = timezone.now()
    order.save(update_fields=["payment_status", "status", "confirmed_at", "updated_at"])

    OrderStatusEvent.objects.create(
        order=order,
        from_status=previous,
        to_status=Order.Status.PAID,
        note=note,
        actor=actor,
    )
    return order


ALLOWED_TRANSITIONS = {
    Order.Status.PAID: {
        Order.Status.PROCESSING,
        Order.Status.CANCELLED,
    },
    Order.Status.PROCESSING: {
        Order.Status.PACKED,
        Order.Status.CANCELLED,
    },
    Order.Status.PACKED: {
        Order.Status.SHIPPED,
        Order.Status.CANCELLED,
    },
    Order.Status.SHIPPED: {
        Order.Status.OUT_FOR_DELIVERY,
    },
    Order.Status.OUT_FOR_DELIVERY: {
        Order.Status.DELIVERED,
    },
}


@transaction.atomic
def transition_order(order, to_status, actor=None, note=""):
    """Move an order through the fulfillment state machine."""
    order = Order.objects.select_for_update().get(pk=order.pk)

    if to_status == Order.Status.CANCELLED:
        return cancel_order(order, actor=actor, reason=note or "Order cancelled")

    allowed = ALLOWED_TRANSITIONS.get(order.status, set())
    if to_status not in allowed:
        raise InvalidOrderState(
            f"Cannot move {order.number} from {order.status} to {to_status}."
        )

    previous = order.status
    order.status = to_status
    if to_status == Order.Status.DELIVERED:
        order.delivered_at = timezone.now()
        order.save(update_fields=["status", "delivered_at", "updated_at"])
    else:
        order.save(update_fields=["status", "updated_at"])

    OrderStatusEvent.objects.create(
        order=order,
        from_status=previous,
        to_status=to_status,
        note=note,
        actor=actor,
    )
    return order


@transaction.atomic
def cancel_order(order, actor=None, reason=""):
    order = Order.objects.select_for_update().get(pk=order.pk)
    if not order.is_cancellable:
        raise InvalidOrderState(f"Order {order.number} cannot be cancelled.")

    previous = order.status

    if order.stock_reservations.filter(
        status=StockReservation.Status.COMMITTED
    ).exists():
        restock_order(order, reason=StockMovement.Reason.CANCELLATION, actor=actor)
    else:
        release_stock(order)

    order.status = Order.Status.CANCELLED
    order.cancelled_at = timezone.now()
    order.save(update_fields=["status", "cancelled_at", "updated_at"])

    OrderStatusEvent.objects.create(
        order=order,
        from_status=previous,
        to_status=Order.Status.CANCELLED,
        note=reason or "Order cancelled",
        actor=actor,
    )
    return order
