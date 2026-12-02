import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail

from .models import Order
from .services import expire_reservations

logger = logging.getLogger(__name__)


def _order_lines(order):
    return "\n".join(
        f"- {item.product_name} x {item.quantity}: INR {item.line_total}"
        for item in order.items.all()
    )


@shared_task
def send_order_confirmation(order_id):
    order = (
        Order.objects.select_related("customer__user")
        .prefetch_related("items")
        .filter(pk=order_id)
        .first()
    )
    if not order:
        return "order-not-found"

    lines = _order_lines(order)
    customer_subject = f"Order {order.number} confirmed — Yessare Tools"
    customer_body = (
        f"Hi {order.shipping_contact_name},\n\n"
        f"Thanks for your order. We have received order {order.number}.\n\n"
        f"{lines}\n\n"
        f"Total: INR {order.grand_total}\n"
        f"Payment: {order.get_payment_method_display()} "
        f"({order.get_payment_status_display()})\n\n"
        f"Track it at https://yessaretools.com/account/orders/{order.number}\n\n"
        f"Yessare Tools\n{settings.STORE_ADDRESS}\n{settings.STORE_PHONE}"
    )

    if order.email:
        send_mail(
            customer_subject,
            customer_body,
            settings.DEFAULT_FROM_EMAIL,
            [order.email],
            fail_silently=True,
        )

    if settings.ORDER_NOTIFICATION_EMAIL:
        staff_body = (
            f"New order {order.number}\n\n"
            f"Customer: {order.shipping_contact_name}\n"
            f"Phone: {order.shipping_phone}\n"
            f"Email: {order.email}\n"
            f"Total: INR {order.grand_total}\n"
            f"Payment: {order.get_payment_method_display()} "
            f"({order.get_payment_status_display()})\n"
            f"Delivery: {order.get_fulfillment_type_display()}\n\n"
            f"{lines}\n\n"
            f"Open the admin: https://yessaretools.com/admin/orders"
        )
        send_mail(
            f"New order {order.number} — Yessare",
            staff_body,
            settings.DEFAULT_FROM_EMAIL,
            [settings.ORDER_NOTIFICATION_EMAIL],
            fail_silently=True,
        )

    return "sent"


@shared_task
def expire_stock_reservations():
    return expire_reservations()
