from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from cart.models import Cart
from cart.services import build_cart

from .serializers import CouponValidateSerializer
from .services import CouponError, validate_coupon


class CouponValidateView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request):
        serializer = CouponValidateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        customer = request.user.customer_profile
        cart, _ = Cart.objects.get_or_create(customer=customer)
        summary = build_cart(cart)

        if summary["issues"]:
            return Response(
                {"detail": " ".join(summary["issues"])},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            result = validate_coupon(
                serializer.validated_data["code"],
                customer,
                summary["lines"],
                serializer.validated_data["payment_method"],
            )
        except CouponError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {
                "valid": True,
                "code": result.coupon.code,
                "description": result.description,
                "discount_total": f"{result.discount_total:.2f}",
            }
        )
