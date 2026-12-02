import logging
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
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
from .models import Order, ReturnRequest, Shipment, ShipmentEvent
from .serializers import (
    AdminOrderListSerializer,
    CheckoutOptionsSerializer,
    CheckoutQuoteSerializer,
    OrderCreateSerializer,
    OrderDetailSerializer,
    OrderListSerializer,
    OrderStatusUpdateSerializer,
    ReturnCreateSerializer,
    ReturnRequestSerializer,
    ReturnStatusUpdateSerializer,
    ShipmentEventWriteSerializer,
    ShipmentSerializer,
    ShipmentWriteSerializer,
)
from .services import (
    InsufficientStock,
    InvalidOrderState,
    InvalidReturnState,
    cancel_order,
    create_order,
    create_return_request,
    money,
    transition_order,
    transition_return_request,
)
from promotions.services import CouponError, redeem_coupon, validate_coupon
from shipping.services import option_dict

from .shipping import get_option, quote_options
from .tasks import send_order_confirmation

logger = logging.getLogger(__name__)

COD = Order.PaymentMethod.COD


def _cart_for(customer):
    cart, _ = Cart.objects.get_or_create(customer=customer)
    return cart


def _address_for(customer, address_id):
    return Address.objects.filter(pk=address_id, customer=customer).first()


def _queue_order_notifications(order_id):
    try:
        send_order_confirmation.delay(order_id)
    except Exception:
        logger.exception("Could not queue order notification for %s", order_id)


def _quote(
    customer,
    address,
    fulfillment_type,
    payment_method,
    coupon_code="",
):
    cart = _cart_for(customer)
    summary = build_cart(cart)

    if summary["issues"]:
        raise ValueError(" ".join(summary["issues"]))
    if not summary["lines"]:
        raise ValueError("Your cart is empty.")

    option = get_option(address, summary["subtotal"], fulfillment_type)

    if payment_method == COD and not option.cod_available:
        raise ValueError("Cash on delivery is not available for this pincode.")

    cod_fee = settings.COD_FEE if payment_method == COD else Decimal("0.00")
    coupon = None
    discount_total = Decimal("0.00")

    if coupon_code:
        try:
            result = validate_coupon(
                coupon_code, customer, summary["lines"], payment_method
            )
        except CouponError as exc:
            raise ValueError(str(exc))
        coupon = result.coupon
        discount_total = result.discount_total

    grand_total = money(
        summary["subtotal"]
        + summary["tax_payable"]
        + option.fee
        + cod_fee
        - discount_total
    )

    return cart, summary, option, cod_fee, grand_total, coupon, discount_total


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
                "options": [option_dict(option) for option in options],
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
            _, summary, option, cod_fee, grand_total, coupon, discount_total = _quote(
                request.user.customer_profile,
                address,
                serializer.validated_data["fulfillment_type"],
                serializer.validated_data["payment_method"],
                serializer.validated_data.get("coupon_code", ""),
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
                "discount_total": f"{discount_total:.2f}",
                "coupon_code": coupon.code if coupon else "",
                "coupon_description": coupon.description if coupon else "",
                "shipping_total": f"{option.fee:.2f}",
                "cod_fee": f"{cod_fee:.2f}",
                "grand_total": f"{grand_total:.2f}",
                "currency": "INR",
                "shipping_option": option_dict(option),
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
            (
                cart,
                summary,
                option,
                cod_fee,
                _,
                coupon,
                discount_total,
            ) = _quote(
                customer,
                address,
                data["fulfillment_type"],
                data["payment_method"],
                data.get("coupon_code", ""),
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
                    discount_total=discount_total,
                    coupon_code=coupon.code if coupon else "",
                    customer_note=data.get("customer_note", ""),
                    idempotency_key=data["idempotency_key"],
                    actor=request.user,
                )
                if coupon:
                    redeem_coupon(coupon, customer, order, discount_total)
                cart.items.all().delete()
                transaction.on_commit(
                    lambda order_id=order.pk: _queue_order_notifications(order_id)
                )
        except (InsufficientStock, ValueError, CouponError) as exc:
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


def _shipment_for(order):
    try:
        return order.shipment
    except Shipment.DoesNotExist:
        return None


class AdminOrderShipmentView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def get(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        shipment = _shipment_for(order)
        return Response(
            {"shipment": ShipmentSerializer(shipment).data if shipment else None}
        )

    def post(self, request, pk):
        return self._upsert(request, pk)

    def patch(self, request, pk):
        return self._upsert(request, pk)

    def _upsert(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        serializer = ShipmentWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        shipment = _shipment_for(order)
        previous_status = shipment.status if shipment else None

        if not shipment:
            if not data.get("carrier"):
                return Response(
                    {"detail": "Carrier is required when creating a shipment."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            shipment = Shipment(order=order, carrier=data["carrier"])

        for field in ("carrier", "service", "tracking_number", "status", "notes"):
            if field in data:
                setattr(shipment, field, data[field])

        if shipment.status in (
            Shipment.Status.PICKED_UP,
            Shipment.Status.IN_TRANSIT,
            Shipment.Status.OUT_FOR_DELIVERY,
        ) and not shipment.shipped_at:
            shipment.shipped_at = timezone.now()

        if shipment.status == Shipment.Status.DELIVERED and not shipment.delivered_at:
            shipment.delivered_at = timezone.now()

        shipment.save()

        if previous_status != shipment.status:
            ShipmentEvent.objects.create(
                shipment=shipment,
                status=shipment.status,
                note="Shipment updated from admin",
            )

        return Response(
            {"shipment": ShipmentSerializer(shipment).data},
            status=status.HTTP_200_OK,
        )


class OrderReturnListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def _order(self, request, number):
        return Order.objects.filter(
            customer=request.user.customer_profile, number=number
        ).first()

    def get(self, request, number):
        order = self._order(request, number)
        if not order:
            return Response(status=status.HTTP_404_NOT_FOUND)

        serializer = ReturnRequestSerializer(
            order.return_requests.all(), many=True
        )
        return Response({"response": serializer.data})

    def post(self, request, number):
        order = self._order(request, number)
        if not order:
            return Response(status=status.HTTP_404_NOT_FOUND)

        serializer = ReturnCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            return_request = create_return_request(
                order,
                request.user.customer_profile,
                data["items"],
                data["reason"],
                data.get("note", ""),
            )
        except (ValueError, InvalidReturnState) as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            ReturnRequestSerializer(return_request).data,
            status=status.HTTP_201_CREATED,
        )


class AdminReturnListView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def get(self, request):
        qs = (
            ReturnRequest.objects.select_related("order", "customer__user")
            .prefetch_related("items__order_item")
            .order_by("-created_at")
        )

        return_status = request.query_params.get("status")
        if return_status:
            qs = qs.filter(status=return_status)

        query = request.query_params.get("q")
        if query:
            qs = qs.filter(
                Q(order__number__icontains=query)
                | Q(customer__user__email__icontains=query)
                | Q(order__shipping_contact_name__icontains=query)
            )

        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = ReturnRequestSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class AdminReturnDetailView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def _get(self, pk):
        return (
            ReturnRequest.objects.select_related("order", "customer__user")
            .prefetch_related("items__order_item")
            .filter(pk=pk)
            .first()
        )

    def get(self, request, pk):
        return_request = self._get(pk)
        if not return_request:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(ReturnRequestSerializer(return_request).data)

    def patch(self, request, pk):
        return_request = self._get(pk)
        if not return_request:
            return Response(status=status.HTTP_404_NOT_FOUND)

        serializer = ReturnStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            transition_return_request(
                return_request,
                serializer.validated_data["status"],
                admin_note=serializer.validated_data.get("admin_note", ""),
                refund_amount=serializer.validated_data.get("refund_amount"),
            )
        except InvalidReturnState as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )

        return_request = self._get(pk)
        return Response(ReturnRequestSerializer(return_request).data)


class AdminShipmentEventView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        shipment = _shipment_for(order)
        if not shipment:
            return Response(
                {"detail": "Create a shipment before adding tracking events."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = ShipmentEventWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        ShipmentEvent.objects.create(
            shipment=shipment,
            status=data["status"],
            location=data.get("location", ""),
            note=data.get("note", ""),
        )

        shipment.status = data["status"]
        if shipment.status in (
            Shipment.Status.PICKED_UP,
            Shipment.Status.IN_TRANSIT,
            Shipment.Status.OUT_FOR_DELIVERY,
        ) and not shipment.shipped_at:
            shipment.shipped_at = timezone.now()
        if shipment.status == Shipment.Status.DELIVERED and not shipment.delivered_at:
            shipment.delivered_at = timezone.now()
        shipment.save()

        return Response(
            {"shipment": ShipmentSerializer(shipment).data},
            status=status.HTTP_201_CREATED,
        )
