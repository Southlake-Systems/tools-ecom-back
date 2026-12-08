"""Attach a ZIP of product photos to a template import.

Files are matched to the imported products the same way the supplier stock
import matches them: by SKU, supplier code, model number or product name,
ignoring case and punctuation.  So ``BSP-550.jpg`` finds the product with SKU
``BSP 550`` and multiple photos can use ``-1``/``_2`` suffixes.
"""

import zipfile

from django.core.files.base import ContentFile

from product.imports.images import (
    _key,
    _names_for_key,
    _safe_name,
    build_index,
)
from product.models.product import Product, ProductImage


def _empty_stats() -> dict:
    return {
        "images_total": 0,
        "images_matched": 0,
        "images_attached": 0,
        "unmatched_images": [],
    }


def attach_images_to_job(job) -> dict:
    """Attach photos from ``job.image_zip`` to this job's imported products."""
    stats = _empty_stats()
    if not job.image_zip:
        return stats

    product_ids = [
        row.get("product_id")
        for row in (job.results or [])
        if row.get("product_id")
    ]
    if not product_ids:
        return stats

    products = list(
        Product.objects.filter(id__in=product_ids).prefetch_related("images")
    )

    matched_keys: set[str] = set()
    attached = 0
    products_with_images: list[int] = []

    with job.image_zip.open("rb") as fh:
        with zipfile.ZipFile(fh) as archive:
            index, total = build_index(archive)
            available = set(archive.namelist())
            all_keys = set(index)

            for product in products:
                keys = [
                    _key(product.sku),
                    _key(product.supplier_code),
                    _key(product.model_number),
                    _key(product.name),
                ]

                names: list[str] = []
                for key in keys:
                    if key and key in index:
                        names = _names_for_key(index[key], key, all_keys)
                        if names:
                            matched_keys.add(key)
                            break

                if not names:
                    continue

                stats["images_matched"] += 1

                # Never duplicate photos on a re-import, but still count the
                # files as matched so they do not appear in "unmatched".
                if product.images.exists():
                    continue
                created_for_product = False

                for position, member in enumerate(names):
                    if member not in available:
                        continue
                    try:
                        info = archive.getinfo(member)
                    except KeyError:
                        continue
                    # Skip absurdly large single images (zip-bomb guard).
                    if info.file_size > 25 * 1024 * 1024:
                        continue
                    try:
                        data = archive.read(member)
                    except (KeyError, zipfile.BadZipFile):
                        continue
                    if not data:
                        continue

                    image = ProductImage(
                        product=product,
                        alt_text=product.name,
                        position=position,
                        is_primary=(position == 0),
                    )
                    image.original.save(
                        _safe_name(member), ContentFile(data), save=True
                    )
                    attached += 1
                    created_for_product = True

                if created_for_product:
                    if product.thumbnail_id is None:
                        product.thumbnail = product.images.order_by(
                            "position", "id"
                        ).first()
                        product.save(update_fields=["thumbnail"])
                    products_with_images.append(product.pk)

    if products_with_images:
        try:
            from product.tasks.process_product_image import queue_image_processing

            queue_image_processing(products_with_images)
        except Exception:
            # Photos are stored; variants will be generated on the next run.
            pass

    unmatched = []
    for key in sorted(all_keys - matched_keys)[:200]:
        unmatched.extend(index[key][:1])

    stats.update(
        {
            "images_total": total,
            "images_attached": attached,
            "unmatched_images": unmatched,
        }
    )

    job.images_total = stats["images_total"]
    job.images_matched = stats["images_matched"]
    job.images_attached = stats["images_attached"]
    job.unmatched_images = stats["unmatched_images"]
    job.save(
        update_fields=[
            "images_total",
            "images_matched",
            "images_attached",
            "unmatched_images",
        ]
    )

    return stats
