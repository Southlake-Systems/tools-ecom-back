import json
import logging

from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models.product import Product, ProductImage
from ..serializers.product_serializer import ProductSerializer
from ..tasks.process_product_image import process_product_images

logger = logging.getLogger(__name__)


def parse_product_payload(request):
    """Return the product dict from a JSON or multipart request.

    JSON clients wrap the fields in ``{"product": {...}}``.  The admin form
    sends the same envelope as a JSON string in a multipart request so product
    images can be attached in the very same call.
    """
    raw = request.data.get("product")

    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None

    if isinstance(raw, dict):
        return raw

    # Plain JSON body (no envelope), e.g. {"name": "...", "brand": 1}
    if request.content_type and "json" in request.content_type:
        return request.data if isinstance(request.data, dict) else None

    return None


def queue_image_processing(product_id):
    """Process variants after the transaction commits.

    A broker outage must never lose an image that is already stored, so
    failures are logged and can be retried later.
    """
    def _process():
        try:
            process_product_images.delay(product_id)
        except Exception:
            logger.exception(
                "Could not queue image processing for product %s", product_id
            )

    transaction.on_commit(_process)


class AddProduct(APIView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        data = parse_product_payload(request)

        if not data:
            return Response(
                {"error": "payload is empty"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        product_id = data.get("id") or request.data.get("product_id")
        product_instance = (
            Product.objects.filter(id=product_id).first() if product_id else None
        )

        serializer = ProductSerializer(
            product_instance, data=data, partial=product_instance is not None
        )

        if not serializer.is_valid():
            return Response(
                {"errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # The form posts any number of files under "images"; "image" is kept
        # for older clients that sent a single file.
        uploads = request.FILES.getlist("images") or request.FILES.getlist("image")

        try:
            with transaction.atomic():
                product = serializer.save()
                created_images = self._attach_images(product, uploads)
                for image in created_images:
                    image["url"] = request.build_absolute_uri(image["url"])
        except IntegrityError as exc:
            logger.warning("Product save failed: %s", exc)
            return Response(
                {
                    "error": "Could not save this product. Check that the SKU "
                    "is unique and the brand exists."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "message": "updated" if product_instance else "created",
                "product_id": product.id,
                "sku": product.sku,
                "slug": product.slug,
                "images": created_images,
            },
            status=status.HTTP_200_OK,
        )

    def _attach_images(self, product, uploads):
        if not uploads:
            return []

        has_primary = product.images.filter(is_primary=True).exists()
        next_position = (product.images.count()) or 0
        created = []

        for offset, upload in enumerate(uploads):
            is_primary = not has_primary and offset == 0
            product_image = ProductImage.objects.create(
                product=product,
                original=upload,
                position=next_position + offset,
                is_primary=is_primary,
            )
            if is_primary and product.thumbnail_id is None:
                product.thumbnail = product_image
                product.save(update_fields=["thumbnail"])

            created.append(
                {
                    "id": product_image.id,
                    "url": product_image.original.url,
                    "is_primary": product_image.is_primary,
                }
            )

        queue_image_processing(product.pk)
        return created
