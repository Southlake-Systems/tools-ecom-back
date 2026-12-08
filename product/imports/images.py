"""Match a ZIP of product photos to staged catalogue rows.

Photo naming contract
---------------------
Name each file after the supplier item code::

    20234.jpg
    2214752.png
    0626T.jpg          # works for the code 0626/T
    698VVC2-2.jpg      # second photo for 698VVC2

Matching is case/punctuation insensitive, so a photo named ``0626T.jpg``
matches the item code ``0626/T``.  If a file is named after the full item name
that also works as a fallback.  Multiple photos per product are supported with
``-1``, ``_2``, ``(3)`` suffixes.
"""

import os
import re
import zipfile
from collections import defaultdict

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}

_SUFFIX_RE = re.compile(
    r"^(?P<base>.+?)(?:[\s_\-]+\(?\d{1,3}\)?|\(\d{1,3}\))$"
)


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def _stem_key(filename: str) -> str:
    stem = os.path.splitext(os.path.basename(filename))[0]
    match = _SUFFIX_RE.match(stem)
    if match and len(match.group("base")) >= 3:
        stem = match.group("base")
    return _key(stem)


def _full_stem_key(filename: str) -> str:
    return _key(os.path.splitext(os.path.basename(filename))[0])


def _names_for_key(files, key, all_keys):
    """Drop files that actually belong to a different row's exact code.

    A photo named ``IBLM16017_1.jpg`` is both "second photo for IBLM16017"
    and "the photo for IBLM16017/1".  When the catalogue has both rows, the
    exact code wins.
    """
    keep = []
    for f in files:
        full = _full_stem_key(f)
        if full != key and full in all_keys:
            continue
        keep.append(f)
    return keep


def _natural_order(name: str):
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", name)
    ]


def build_index(zf: zipfile.ZipFile) -> tuple[dict[str, list[str]], int]:
    index: dict[str, list[str]] = defaultdict(list)
    total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        if "__MACOSX" in info.filename or os.path.basename(info.filename).startswith("."):
            continue
        if os.path.splitext(info.filename)[1].lower() not in IMAGE_EXTENSIONS:
            continue
        stripped = _stem_key(info.filename)
        # Also index the full stem.  Supplier codes can legitimately end in
        # "/2" or "-1" (e.g. IBLTD13100/2); without this, the multi-photo
        # suffix rule would hide the real code.
        full = _key(os.path.splitext(os.path.basename(info.filename))[0])
        keys = {k for k in (stripped, full) if k}
        if not keys:
            continue
        for key in keys:
            index[key].append(info.filename)
        total += 1

    for key in index:
        index[key].sort(key=_natural_order)
    return index, total


def match_images(job) -> dict:
    """Index the job's image ZIP and attach file names to staged rows."""
    from django.utils import timezone

    from product.models.catalog_import import CatalogImportJob

    if not job.image_zip:
        raise ValueError("Upload an image ZIP first.")

    with job.image_zip.open("rb") as fh:
        with zipfile.ZipFile(fh) as zf:
            index, total = build_index(zf)

    matched_keys = set()
    rows = list(job.rows.all())
    all_keys = set()
    row_keys = {}
    for row in rows:
        keys = [k for k in (_key(row.item_code), _key(row.item_name)) if k]
        row_keys[row.pk] = keys
        all_keys.update(keys)

    for row in rows:
        names = []
        for key in row_keys[row.pk]:
            if key in index:
                names = _names_for_key(index[key], key, all_keys)
            if names:
                matched_keys.add(key)
                break

        row.image_names = names
        row.image_matched = bool(names)
        row.save(update_fields=["image_names", "image_matched"])

    all_keys = set(index)
    unmatched = sorted(all_keys - matched_keys)
    # Show the original file names rather than only the normalised key.
    unmatched_files = []
    for key in unmatched[:200]:
        unmatched_files.extend(index[key][:2])

    job.images_total = total
    job.images_matched = len(matched_keys)
    job.image_rows_matched = job.rows.filter(image_matched=True).count()
    job.image_rows_unmatched = job.rows.filter(image_matched=False).count()
    job.unmatched_images = unmatched_files
    job.save(
        update_fields=[
            "images_total",
            "images_matched",
            "image_rows_matched",
            "image_rows_unmatched",
            "unmatched_images",
        ]
    )

    if job.status == CatalogImportJob.Status.DONE:
        _attach_for_existing_products(job)

    return {
        "images_total": total,
        "images_matched": len(matched_keys),
        "image_rows_matched": job.image_rows_matched,
        "image_rows_unmatched": job.image_rows_unmatched,
        "unmatched_images": unmatched_files,
        "matched_at": timezone.now().isoformat(),
    }


def _safe_name(member: str) -> str:
    base = os.path.basename(member) or "product-image"
    return re.sub(r"[^A-Za-z0-9._-]", "_", base)


def attach_images(job, row_iterator=None) -> tuple[int, list[int]]:
    """Attach matched photos to committed products.

    Returns ``(images_attached, product_ids_to_process)``.
    """
    from django.core.files.base import ContentFile

    from product.models.product import ProductImage

    if not job.image_zip:
        return 0, []

    rows = row_iterator if row_iterator is not None else job.rows.all()
    product_ids: list[int] = []
    attached = 0

    with job.image_zip.open("rb") as fh:
        with zipfile.ZipFile(fh) as zf:
            available = set(zf.namelist())
            for row in rows:
                if not row.product_id or not row.image_names:
                    continue
                product = row.product
                if product.images.exists():
                    continue

                created_for_product = False
                for position, member in enumerate(row.image_names):
                    if member not in available:
                        continue
                    try:
                        data = zf.read(member)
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
                    product_ids.append(product.pk)

    return attached, product_ids


def _attach_for_existing_products(job) -> int:
    attached, product_ids = attach_images(job)
    if product_ids:
        from product.tasks.process_product_image import queue_image_processing

        queue_image_processing(product_ids)
    return attached
