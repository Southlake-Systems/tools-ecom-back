from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from product.models.product import Product

from .models import WishlistItem
from .serializers import WishlistItemSerializer, WishlistToggleSerializer


def _items(customer):
    return (
        WishlistItem.objects.filter(customer=customer)
        .select_related("product", "product__price", "product__brand")
        .prefetch_related("product__images__variants")
    )


class WishlistView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request):
        serializer = WishlistItemSerializer(
            _items(request.user.customer_profile),
            many=True,
            context={"request": request},
        )
        return Response({"response": serializer.data})


class WishlistToggleView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request):
        serializer = WishlistToggleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        product = Product.objects.filter(
            pk=serializer.validated_data["product_id"], is_active=True
        ).first()
        if not product:
            return Response(
                {"detail": "Product not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        customer = request.user.customer_profile
        item = WishlistItem.objects.filter(
            customer=customer, product=product
        ).first()

        if item:
            item.delete()
            return Response({"wishlisted": False})

        WishlistItem.objects.create(customer=customer, product=product)
        return Response({"wishlisted": True}, status=status.HTTP_201_CREATED)


class WishlistItemView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def delete(self, request, pk):
        item = WishlistItem.objects.filter(
            pk=pk, customer=request.user.customer_profile
        ).first()
        if not item:
            return Response(status=status.HTTP_404_NOT_FOUND)
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
