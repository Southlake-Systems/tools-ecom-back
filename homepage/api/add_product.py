from django.db.models import Max
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from product.models.product import Product

from ..models import HomeSection, SectionProduct
from ..serializers.homepage_serializer import HomeSectionAdminSerializer


class AddProductsToSectionView(APIView):
    """Append products to a manual section, keeping the chosen order."""

    def post(self, request):
        section = get_object_or_404(
            HomeSection, id=request.data.get("section_id")
        )
        product_ids = request.data.get("product_ids", [])

        if not isinstance(product_ids, list) or not product_ids:
            return Response(
                {"product_ids": "Must be a non-empty list."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        products = Product.objects.filter(id__in=product_ids)
        found_ids = set(products.values_list("id", flat=True))
        missing = sorted(set(product_ids) - found_ids)
        if missing:
            return Response(
                {"product_ids": f"Invalid ids: {missing}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing = set(
            SectionProduct.objects.filter(
                section=section, product__in=products
            ).values_list("product_id", flat=True)
        )
        next_position = (
            SectionProduct.objects.filter(section=section).aggregate(
                value=Max("position")
            )["value"]
            or 0
        ) + 1

        new_links = []
        for product_id in product_ids:
            if product_id in existing:
                continue
            new_links.append(
                SectionProduct(
                    section=section,
                    product_id=product_id,
                    position=next_position,
                )
            )
            next_position += 1
            existing.add(product_id)

        SectionProduct.objects.bulk_create(new_links)

        return Response(
            HomeSectionAdminSerializer(
                section, context={"request": request}
            ).data
        )
