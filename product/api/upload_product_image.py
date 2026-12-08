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

        product_id = request.data.get("product_id") or request.data.get("product")
        # Accept both field names: the product form uses "images"
        # (multi-file) while older clients sent a single "image".
        images = request.FILES.getlist("images") or request.FILES.getlist("image")

        if not product_id:
            return Response({"error": "product_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        if not images:
            return Response({"error": "images is required"}, status=status.HTTP_400_BAD_REQUEST)

        product = get_object_or_404(Product, id=product_id)

        has_primary = product.images.filter(is_primary=True).exists()
        next_position = product.images.count() or 0
        created = []

        for offset, image in enumerate(images):
            is_primary = not has_primary and offset == 0
            product_image = ProductImage.objects.create(
                product=product,
                original=image,
                position=next_position + offset,
                is_primary=is_primary,
            )
            if is_primary and product.thumbnail_id is None:
                product.thumbnail = product_image
                product.save(update_fields=["thumbnail"])

            created.append(
                {
                    "id": product_image.id,
                    "original": product_image.original.url,
                    "is_primary": product_image.is_primary,
                }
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
                # Single-image fields kept for the existing edit screen.
                "id": created[0]["id"],
                "original": created[0]["original"],
                "images": created,
            },
            status=status.HTTP_201_CREATED,
        )
