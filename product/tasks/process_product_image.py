from io import BytesIO
import os

from celery import shared_task
from django.core.files.base import ContentFile
from PIL import Image

from ..models.product import ProductImage, ProductImageVariant


QUALITY_CONFIG = {
    "LOW": {"width": 300, "quality": 40},
    "MID": {"width": 800, "quality": 70},
    "HIGH": {"width": 1400, "quality": 90},
}


def process_images(product_id: int) -> int:
    """Create LOW/MID/HIGH variants for every unprocessed image of a product.

    Returns the number of images processed.  Safe to call repeatedly.
    """
    product_images = ProductImage.objects.filter(
        product_id=product_id, is_processed=False
    )

    processed = 0
    for product_image in product_images:
        if not product_image.original:
            continue

        img = Image.open(product_image.original)
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")

        for quality_name, config in QUALITY_CONFIG.items():
            width = config["width"]
            quality = config["quality"]

            ratio = width / img.width
            height = int(img.height * ratio)
            resized = img.resize((width, height), Image.LANCZOS)

            buffer = BytesIO()
            resized.save(buffer, format="JPEG", quality=quality, optimize=True)
            buffer.seek(0)

            original_name = os.path.splitext(
                os.path.basename(product_image.original.name)
            )[0]
            filename = (
                f"product_{product_image.product.id}/"
                f"{quality_name.lower()}/"
                f"{original_name}.jpg"
            )

            variant = ProductImageVariant.objects.filter(
                image=product_image, quality=quality_name
            ).first()
            if variant is None:
                variant = ProductImageVariant(
                    image=product_image, quality=quality_name
                )
            if not variant.file:
                variant.file.save(
                    filename, ContentFile(buffer.getvalue()), save=True
                )

        product_image.is_processed = True
        product_image.save(update_fields=["is_processed"])
        processed += 1

    return processed


@shared_task(bind=True, max_retries=3)
def process_product_images(self, product_id):
    try:
        count = process_images(product_id)
        return f"Processed {count} image(s)" if count else "No unprocessed images found"
    except Exception as exc:  # pragma: no cover - retry path
        raise self.retry(exc=exc, countdown=10)


@shared_task(bind=True, max_retries=2)
def process_images_for_products(self, product_ids):
    """Process a batch of products (used after a catalogue image import)."""
    processed = 0
    failed = 0
    for product_id in product_ids:
        try:
            process_images(product_id)
            processed += 1
        except Exception:
            failed += 1
    return {"processed": processed, "failed": failed}


def queue_image_processing(product_ids, chunk_size: int = 200) -> int:
    """Split a large list of product ids into manageable Celery tasks."""
    product_ids = list(product_ids)
    for start in range(0, len(product_ids), chunk_size):
        process_images_for_products.delay(product_ids[start : start + chunk_size])
    return len(product_ids)
