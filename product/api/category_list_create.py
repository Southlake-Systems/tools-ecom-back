from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from ..models.category import Category
from ..serializers.category_serializer import (
    CategorySerializer,
    StorefrontCategorySerializer,
)


class CategoryListCreateView(APIView):
    """GET all categories, POST to create a new category."""

    def get(self, request):
        categories = Category.objects.all()
        include_all = request.query_params.get("all") == "true"
        if not include_all:
            categories = categories.filter(is_active=True)

        categories = categories.order_by("position", "name")
        serializer = StorefrontCategorySerializer(
            categories, many=True, context={"request": request}
        )
        return Response({"response": serializer.data})

    def post(self, request):
        # Treat a name that only differs by case as the same category so the
        # inline "create category" option in the product form never produces
        # near-duplicate rows such as "Power Tools" and "power tools".
        name = (request.data.get("name") or "").strip()
        existing = (
            Category.objects.filter(name__iexact=name).first() if name else None
        )
        if existing is not None:
            return Response(
                {
                    "message": "exists",
                    "category": CategorySerializer(existing).data,
                },
                status=status.HTTP_200_OK,
            )

        serializer = CategorySerializer(data=request.data)

        if serializer.is_valid():
            category = serializer.save()
            return Response(
                {
                    "message": "created",
                    "category": CategorySerializer(category).data,
                },
                status=status.HTTP_201_CREATED
            )

        return Response(
            {"errors": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST
        )
