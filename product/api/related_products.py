from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminOrPanelReadOnly
from product.models.product import Product, RelatedProduct
from product.related import related_products_detail
from product.serializers.home_page import HomeProductSerializer


class RelatedProductsView(APIView):
    """Public related products for a product page."""

    def get(self, request, product_id):
        product = get_object_or_404(
            Product, id=product_id, is_active=True
        )
        limit = request.query_params.get("limit", 5)
        detail = related_products_detail(product, limit)

        serializer = HomeProductSerializer(
            detail["resolved"], many=True, context={"request": request}
        )

        return Response(
            {
                "count": len(detail["resolved"]),
                "manual_count": len(detail["manual"]),
                "results": serializer.data,
            }
        )


class RelatedProductsManageView(APIView):
    """Staff view and editor for manual related products."""

    permission_classes = [IsAdminOrPanelReadOnly]

    def _payload(self, product, request):
        detail = related_products_detail(product, 12)
        context = {"request": request}

        return {
            "manual_ids": [item.pk for item in detail["manual"]],
            "manual": HomeProductSerializer(
                detail["manual"], many=True, context=context
            ).data,
            "auto": HomeProductSerializer(
                detail["auto"], many=True, context=context
            ).data,
            "resolved": HomeProductSerializer(
                detail["resolved"], many=True, context=context
            ).data,
        }

    def get(self, request, product_id):
        product = get_object_or_404(Product, id=product_id)
        return Response(self._payload(product, request))

    def put(self, request, product_id):
        product = get_object_or_404(Product, id=product_id)
        raw_ids = request.data.get("product_ids", [])

        if not isinstance(raw_ids, list):
            return Response(
                {"product_ids": "Expected a list of product ids."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ordered_ids = []
        seen = set()
        for value in raw_ids:
            try:
                pk = int(value)
            except (TypeError, ValueError):
                return Response(
                    {"product_ids": f"Invalid product id: {value}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if pk == product.pk:
                return Response(
                    {"product_ids": "A product cannot be related to itself."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if pk in seen:
                continue
            seen.add(pk)
            ordered_ids.append(pk)

        found = set(
            Product.objects.filter(pk__in=ordered_ids).values_list(
                "pk", flat=True
            )
        )
        missing = [pk for pk in ordered_ids if pk not in found]
        if missing:
            return Response(
                {"product_ids": f"Unknown product ids: {missing}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            RelatedProduct.objects.filter(source=product).delete()
            RelatedProduct.objects.bulk_create(
                [
                    RelatedProduct(
                        source=product, product_id=pk, position=index
                    )
                    for index, pk in enumerate(ordered_ids)
                ]
            )

        return Response(self._payload(product, request))
