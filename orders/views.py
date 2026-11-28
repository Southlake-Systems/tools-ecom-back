from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer

from .models import Order
from .serializers import OrderDetailSerializer, OrderListSerializer
from .services import InvalidOrderState, cancel_order


class OrderListView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request):
        orders = (
            Order.objects.filter(customer=request.user.customer_profile)
            .prefetch_related("items")
            .order_by("-created_at")
        )
        serializer = OrderListSerializer(orders, many=True)
        return Response({"response": serializer.data})


class OrderDetailView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request, number):
        order = (
            Order.objects.filter(
                customer=request.user.customer_profile, number=number
            )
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

        order.refresh_from_db()
        return Response(OrderDetailSerializer(order).data)
