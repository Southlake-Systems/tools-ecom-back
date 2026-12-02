import logging
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminOrPanelReadOnly, IsCustomer
from cart.models import Cart
from cart.services import build_cart
from customers.models import Address

from .invoices import build_invoice_pdf
from .models import Order
from .serializers import (
    AdminOrderListSerializer,
    CheckoutOptionsSerializer,
    CheckoutQuoteSerializer,
    OrderCreateSerializer,
    OrderDetailSerializer,
    OrderListSerializer,
    OrderStatusUpdateSerializer,
)
from .services import (
    InsufficientStock,
    InvalidOrderState,
    cancel_order,
    create_order,
    money,
    transition_order,
)
from .shipping import get_option, quote_options
from .tasks import send_order_confirmation

logger = logging.getLogger(__name__)

COD = Order.PaymentMethod.COD


def _cart_for(customer):
    cart, _ = Cart.objects.get_or_create(customer=customer)
    return cart


def _address_for(customer, address_id):
    return Address.objects.filter(pk=address_id, customer=customer).first()


def _option_dict(option):
    return {
        "type": option.type,
        "label": option.label,
        "fee": f"{option.fee:.2f}",
        "eta": option.eta,
        "note": option.note,
    }


def _queue_order_notifications(order_id):
    try:
        send_order_confirmation.delay(order_id)
    except Exception:
        logger.exception("Could not queue order notification for %s", order_id)


def _quote(customer, address, fulfillment_type, payment_method):
    cart = _cart_for(customer)
    summary = build_cart(cart)

    if summary["issues"]:
        raise ValueError(" ".join(summary["issues"]))
    if not summary["lines"]:
        raise ValueError("Your cart is empty.")

    option = get_option(address, summary["subtotal"], fulfillment_type)
    cod_fee = settings.COD_FEE if payment_method == COD else Decimal("0.00")
    grand_total = money(
        summary["subtotal"] + summary["tax_payable"] + option.fee + cod_fee
    )

    return cart, summary, option, cod_fee, grand_total


class CheckoutOptionsView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request):
        serializer = CheckoutOptionsSerializer(
            data=request.data,
            context={"customer": request.user.customer_profile},
        )
        serializer.is_valid(raise_exception=True)

        address = _address_for(
            request.user.customer_profile, serializer.validated_data["address_id"]
        )
        if not address:
            return Response(
                {"detail": "Address not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        summary = build_cart(_cart_for(request.user.customer_profile))
        options = quote_options(address, summary["subtotal"])

        return Response(
            {
                "subtotal": f"{summary['subtotal']:.2f}",
                "item_count": summary["item_count"],
                "options": [_option_dict(option) for option in options],
                "issues": summary["issues"],
            }
        )


class CheckoutQuoteView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request):
        serializer = CheckoutQuoteSerializer(
            data=request.data,
            context={"customer": request.user.customer_profile},
        )
        serializer.is_valid(raise_exception=True)

        address = _address_for(
            request.user.customer_profile, serializer.validated_data["address_id"]
        )
        if not address:
            return Response(
                {"detail": "Address not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            _, summary, option, cod_fee, grand_total = _quote(
                request.user.customer_profile,
                address,
                serializer.validated_data["fulfillment_type"],
                serializer.validated_data["payment_method"],
            )
        except ValueError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {
                "item_count": summary["item_count"],
                "subtotal": f"{summary['subtotal']:.2f}",
                "tax_total": f"{summary['tax_total']:.2f}",
                "tax_payable": f"{summary['tax_payable']:.2f}",
                "discount_total": "0.00",
                "shipping_total": f"{option.fee:.2f}",
                "cod_fee": f"{cod_fee:.2f}",
                "grand_total": f"{grand_total:.2f}",
                "currency": "INR",
                "shipping_option": _option_dict(option),
                "issues": summary["issues"],
            }
        )


class OrderListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request):
        orders = (
            Order.objects.filter(customer=request.user.customer_profile)
            .prefetch_related("items")
            .order_by("-created_at")
        )
        serializer = OrderListSerializer(orders, many=True)
        return Response({"response": serializer.data})

    def post(self, request):
        serializer = OrderCreateSerializer(
            data=request.data,
            context={"customer": request.user.customer_profile},
        )
        serializer.is_valid(raise_exception=True)

        customer = request.user.customer_profile
        address = serializer.address
        data = serializer.validated_data

        # Replayed checkout: return the original order even though the cart
        # has already been cleared by the first successful request.
        existing = Order.objects.filter(
            idempotency_key=data["idempotency_key"]
        ).first()
        if existing:
            if existing.customer_id != customer.pk:
                return Response(
                    {"detail": "This idempotency key belongs to another order."},
                    status=status.HTTP_409_CONFLICT,
                )
            existing = (
                Order.objects.select_related("customer__user")
                .prefetch_related("items", "status_events", "payments")
                .get(pk=existing.pk)
            )
            return Response(
                OrderDetailSerializer(existing).data,
                status=status.HTTP_200_OK,
            )

        try:
            cart, summary, option, cod_fee, _ = _quote(
                customer,
                address,
                data["fulfillment_type"],
                data["payment_method"],
            )
        except ValueError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )

        items = [
            {"product_id": line.product.pk, "quantity": line.quantity}
            for line in summary["lines"]
        ]

        try:
            with transaction.atomic():
                order = create_order(
                    customer=customer,
                    items=items,
                    shipping_address=address,
                    payment_method=data["payment_method"],
                    fulfillment_type=data["fulfillment_type"],
                    shipping_total=option.fee,
                    cod_fee=cod_fee,
                    customer_note=data.get("customer_note", ""),
                    idempotency_key=data["idempotency_key"],
                    actor=request.user,
                )
                cart.items.all().delete()
                transaction.on_commit(
                    lambda order_id=order.pk: _queue_order_notifications(order_id)
                )
        except (InsufficientStock, ValueError) as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )

        order = (
            Order.objects.select_related("customer__user")
            .prefetch_related("items", "status_events", "payments")
            .get(pk=order.pk)
        )
        return Response(
            OrderDetailSerializer(order).data, status=status.HTTP_201_CREATED
        )


class OrderDetailView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request, number):
        order = (
            Order.objects.filter(
                customer=request.user.customer_profile, number=number
            )
            .select_related("customer__user")
            .prefetch_related("items", "status_events", "payments")
            .first()
        )
        if not order:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(OrderDetailSerializer(order).data)


class OrderCancelView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request, number):
        order = Order.objects.filter(
            customer=request.user.customer_profile, number=number
        ).first()
        if not order:
            return Response(status=status.HTTP_404_NOT_FOUND)

        try:
            cancel_order(
                order,
                actor=request.user,
                reason=request.data.get("reason", "Cancelled by customer"),
            )
        except InvalidOrderState as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )

        order = (
            Order.objects.select_related("customer__user")
            .prefetch_related("items", "status_events", "payments")
            .get(pk=order.pk)
        )
        return Response(OrderDetailSerializer(order).data)


class OrderInvoiceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, number):
        qs = Order.objects.select_related("customer__user").prefetch_related(
            "items"
        )
        if not (request.user.is_staff or request.user.is_superuser):
            qs = qs.filter(customer=request.user.customer_profile)

        order = qs.filter(number=number).first()
        if not order:
            return Response(status=status.HTTP_404_NOT_FOUND)

        pdf = build_invoice_pdf(order)
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = (
            f'attachment; filename="invoice-{order.number}.pdf"'
        )
        return response


class AdminOrderListView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def get(self, request):
        qs = (
            Order.objects.select_related("customer__user")
            .prefetch_related("items")
            .order_by("-created_at")
        )

        order_status = request.query_params.get("status")
        if order_status:
            qs = qs.filter(status=order_status)

        payment_status = request.query_params.get("payment_status")
        if payment_status:
            qs = qs.filter(payment_status=payment_status)

        query = request.query_params.get("q")
        if query:
            qs = qs.filter(
                Q(number__icontains=query)
                | Q(customer__user__email__icontains=query)
                | Q(shipping_contact_name__icontains=query)
                | Q(phone__icontains=query)
            )

        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = AdminOrderListSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class AdminOrderDetailView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def get(self, request, pk):
        order = (
            Order.objects.select_related("customer__user")
            .prefetch_related("items", "status_events", "payments")
            .filter(pk=pk)
            .first()
        )
        if not order:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(OrderDetailSerializer(order).data)


class AdminOrderStatusView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def patch(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        serializer = OrderStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            transition_order(
                order,
                serializer.validated_data["status"],
                actor=request.user,
                note=serializer.validated_data.get("note", ""),
            )
        except InvalidOrderState as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )

        order = (
            Order.objects.select_related("customer__user")
            .prefetch_related("items", "status_events", "payments")
            .get(pk=order.pk)
        )
        return Response(OrderDetailSerializer(order).data)
