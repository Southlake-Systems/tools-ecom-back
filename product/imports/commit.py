"""Commit a reviewed catalogue import into the live Product tables."""

import math

from django.db import transaction
from django.utils import timezone

from brands.models import Brand
from product.models.catalog_import import CatalogImportJob, CatalogImportRow
from product.models.product import Product, ProductPrice
from .images import attach_images
from .supplier_stock import normalize_code


GENERIC_BRAND_NAME = "Generic"


def _generic_brand() -> Brand:
    brand = Brand.objects.filter(name__iexact=GENERIC_BRAND_NAME).first()
    if brand is None:
        brand = Brand.objects.create(name=GENERIC_BRAND_NAME)
    return brand


def _find_product(row, brand: Brand) -> Product | None:
    product = Product.objects.filter(catalog_key=row.group_key).first()
    if product is not None:
        return product

    if row.item_code:
        product = (
            Product.objects.filter(supplier_code__iexact=row.item_code)
            .order_by("id")
            .first()
        )
        if product is not None:
            return product
        # Only adopt a manually-created product (no supplier code) by name.
        # Two different supplier codes with the same display name must stay
        # separate products.
        return (
            Product.objects.filter(
                name__iexact=row.item_name, brand=brand, supplier_code=""
            )
            .order_by("id")
            .first()
        )

    return (
        Product.objects.filter(name__iexact=row.item_name, brand=brand)
        .order_by("id")
        .first()
    )


def _make_sku(product: Product, code: str) -> str | None:
    if not code:
        return None
    sku = normalize_code(code)[:64]
    if not sku:
        return None
    exists = Product.objects.exclude(pk=product.pk).filter(sku=sku).exists()
    return None if exists else sku


def _stock_quantity(value) -> int:
    # Negative closing stock happens when returns/adjustments exceed sales.
    # The web catalogue cannot sell negative stock, so clamp at zero.
    return max(0, int(math.floor(float(value) + 0.5)))


def _commit_row(row: CatalogImportRow, generic: Brand) -> tuple[Product, bool]:
    brand = row.brand or generic
    product = _find_product(row, brand)
    created = product is None
    if product is None:
        product = Product(name=row.item_name, brand=brand)

    product.name = row.item_name
    product.brand = brand
    if row.item_code:
        product.supplier_code = row.item_code[:64]
        if not product.model_number or product.model_number == "None":
            product.model_number = row.item_code[:200]
        if not product.sku:
            product.sku = _make_sku(product, row.item_code)

    if product.catalog_key is None:
        product.catalog_key = row.group_key

    product.stock = _stock_quantity(row.quantity)
    priced = row.rate is not None and row.rate > 0
    product.is_active = priced
    product.save()

    price = row.rate if priced else 0
    ProductPrice.objects.update_or_create(
        product=product,
        defaults={
            "mrp": price,
            "selling_price": price,
            "discount_rate": 0,
        },
    )

    row.product = product
    row.save(update_fields=["product"])
    return product, created


def run_commit(job: CatalogImportJob) -> dict:
    job.status = CatalogImportJob.Status.COMMITTING
    job.started_at = timezone.now()
    job.products_processed = 0
    job.created_count = 0
    job.updated_count = 0
    job.failed_count = 0
    job.errors = []
    job.save(
        update_fields=[
            "status",
            "started_at",
            "products_processed",
            "created_count",
            "updated_count",
            "failed_count",
            "errors",
        ]
    )

    generic = _generic_brand()
    rows = job.rows.select_related("brand").order_by("row_number")

    created = updated = failed = 0
    errors: list[dict] = []

    try:
        for processed, row in enumerate(rows.iterator(), start=1):
            try:
                with transaction.atomic():
                    _product, was_created = _commit_row(row, generic)
                if was_created:
                    created += 1
                else:
                    updated += 1
            except Exception as exc:  # keep importing the remaining rows
                failed += 1
                if len(errors) < 200:
                    errors.append(
                        {
                            "row": row.row_number,
                            "item": row.item_name,
                            "error": str(exc),
                        }
                    )

            if processed % 100 == 0:
                CatalogImportJob.objects.filter(pk=job.pk).update(
                    products_processed=processed,
                    created_count=created,
                    updated_count=updated,
                    failed_count=failed,
                    errors=errors,
                )

        images_attached = 0
        try:
            if job.image_zip:
                product_ids: list[int] = []
                images_attached, product_ids = attach_images(
                    job, job.rows.select_related("product")
                )
                if product_ids:
                    from product.tasks.process_product_image import (
                        queue_image_processing,
                    )

                    queue_image_processing(product_ids)
        except Exception as exc:
            # Products are already committed; a broken photo pack must not mark
            # the whole import as failed.
            errors.append({"error": f"Photos could not be attached: {exc}"})

        job.products_processed = job.product_count
        job.created_count = created
        job.updated_count = updated
        job.failed_count = failed
        job.images_attached = images_attached
        job.errors = errors
        job.status = CatalogImportJob.Status.DONE
        job.completed_at = timezone.now()
        job.save()

        return {
            "created": created,
            "updated": updated,
            "failed": failed,
            "images_attached": images_attached,
        }

    except Exception as exc:
        job.status = CatalogImportJob.Status.FAILED
        job.errors = errors + [{"error": str(exc)}]
        job.completed_at = timezone.now()
        job.save(update_fields=["status", "errors", "completed_at"])
        raise
