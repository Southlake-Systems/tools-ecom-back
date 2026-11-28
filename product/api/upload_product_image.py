import logging

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from product.models.product import Product, ProductImage

logger = logging.getLogger(__name__)
from product.tasks.process_product_image import process_product_images


class UploadProductImage(APIView):

    parser_classes = [MultiPartParser]

    def post(self, request):

        product_id = request.data.get("product_id")
        image = request.FILES.get("images")

        if not product_id:
            return Response({"error": "product_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        if not image:
            return Response({"error": "images is required"}, status=status.HTTP_400_BAD_REQUEST)

        product = get_object_or_404(Product, id=product_id)

        product_image = ProductImage.objects.create(
            product=product,
            original=image
        )
        try:
            process_product_images.delay(product.pk)
        except Exception:
            # The image is already stored; processing can be retried from the
            # admin or a management command if the broker is unavailable.
            logger.exception("Could not queue image processing for product %s", product.pk)

        return Response(
            {
                "message": "uploaded",
                "id": product_image.id,
                "original": product_image.original.url,
            },
            status=status.HTTP_201_CREATED,
        )