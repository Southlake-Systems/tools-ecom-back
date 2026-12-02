from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from orders.services import available_stock
from product.models.product import Product

from .models import Cart, CartItem
from .serializers import (
    CartItemUpdateSerializer,
    CartItemWriteSerializer,
    CartSerializer,
)
from .services import build_cart


def get_cart(request):
    cart, _ = Cart.objects.get_or_create(customer=request.user.customer_profile)
    return cart


def cart_response(cart, request):
    return Response(CartSerializer(cart, context={"request": request}).data)


class CartView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request):
        return cart_response(get_cart(request), request)

    def delete(self, request):
        cart = get_cart(request)
        cart.items.all().delete()
        return cart_response(cart, request)


class CartItemCreateView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request):
        serializer = CartItemWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        product = Product.objects.filter(
            pk=serializer.validated_data["product_id"], is_active=True
        ).first()
        if not product:
            return Response(
                {"detail": "This product is not available."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if getattr(product, "price", None) is None:
            return Response(
                {"detail": "This product has no price configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cart = get_cart(request)
        quantity = serializer.validated_data["quantity"]
        existing = cart.items.filter(product=product).first()
        new_quantity = (existing.quantity if existing else 0) + quantity
        available = available_stock(product)

        if new_quantity > available:
            return Response(
                {
                    "detail": f"Only {available} of {product.name} left in stock.",
                    "available_stock": available,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if existing:
            existing.quantity = new_quantity
            existing.save(update_fields=["quantity", "updated_at"])
        else:
            CartItem.objects.create(
                cart=cart, product=product, quantity=new_quantity
            )

        return cart_response(cart, request)


class CartItemDetailView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def patch(self, request, pk):
        cart = get_cart(request)
        item = cart.items.filter(pk=pk).select_related("product").first()
        if not item:
            return Response(status=status.HTTP_404_NOT_FOUND)

        serializer = CartItemUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        quantity = serializer.validated_data["quantity"]

        if quantity == 0:
            item.delete()
            return cart_response(cart, request)

        available = available_stock(item.product)
        if quantity > available:
            return Response(
                {
                    "detail": f"Only {available} of {item.product.name} left in stock.",
                    "available_stock": available,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        item.quantity = quantity
        item.save(update_fields=["quantity", "updated_at"])
        return cart_response(cart, request)

    def delete(self, request, pk):
        cart = get_cart(request)
        item = cart.items.filter(pk=pk).first()
        if not item:
            return Response(status=status.HTTP_404_NOT_FOUND)
        item.delete()
        return cart_response(cart, request)


class CartValidateView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request):
        cart = get_cart(request)
        summary = build_cart(cart)
        return Response(
            {
                "valid": not summary["issues"],
                "issues": summary["issues"],
                "item_count": summary["item_count"],
            }
        )
