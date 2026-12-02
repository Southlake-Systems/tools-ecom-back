from django.db.models import Avg, Count
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from orders.models import Order, OrderItem
from product.models.product import Product

from .models import Review
from .serializers import ReviewCreateSerializer, ReviewSerializer


class ProductReviewListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, product_id):
        product = get_object_or_404(Product, pk=product_id)
        reviews = Review.objects.filter(product=product, is_approved=True).select_related(
            "customer__user"
        )
        aggregate = reviews.aggregate(
            average=Avg("rating"), count=Count("id")
        )
        return Response(
            {
                "average_rating": (
                    round(float(aggregate["average"]), 1)
                    if aggregate["average"]
                    else None
                ),
                "review_count": aggregate["count"],
                "results": ReviewSerializer(reviews, many=True).data,
            }
        )


def _delivered_item(customer, product_id):
    return (
        OrderItem.objects.filter(
            order__customer=customer,
            order__status=Order.Status.DELIVERED,
            product_id=product_id,
        )
        .select_related("order")
        .first()
    )


class ProductReviewEligibilityView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request, product_id):
        customer = request.user.customer_profile
        existing = Review.objects.filter(
            product_id=product_id, customer=customer
        ).first()
        item = _delivered_item(customer, product_id)

        return Response(
            {
                "can_review": bool(item and not existing),
                "has_reviewed": bool(existing),
                "review_approved": existing.is_approved if existing else None,
                "review": ReviewSerializer(existing).data if existing else None,
            }
        )


class ProductReviewCreateView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request, product_id):
        product = get_object_or_404(Product, pk=product_id)
        customer = request.user.customer_profile

        if Review.objects.filter(product=product, customer=customer).exists():
            return Response(
                {"detail": "You have already reviewed this product."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        order_item = _delivered_item(customer, product_id)
        if not order_item:
            return Response(
                {
                    "detail": "Reviews are available after the product has been delivered."
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ReviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        review = Review.objects.create(
            product=product,
            customer=customer,
            order_item=order_item,
            rating=serializer.validated_data["rating"],
            title=serializer.validated_data.get("title", ""),
            body=serializer.validated_data["body"],
            is_approved=False,
        )

        return Response(
            {
                "message": "Review submitted for moderation.",
                "review": ReviewSerializer(review).data,
            },
            status=status.HTTP_201_CREATED,
        )
