"""Photo Inbox: upload photos without renaming, then assign them in bulk.

Sources
-------
- ZIP / folder upload of phone photos (any filenames).
- Manual single/multiple upload.
- Brand brochure PDFs.  Product images are extracted from the PDF and the
  page's text layer is used to suggest which products the image belongs to.

Nothing is attached to a product until staff accept a suggestion or assign an
asset explicitly.
"""

import hashlib
import io
import os
import re
import subprocess
import zipfile
from collections import Counter

from django.core.files.base import ContentFile
from django.utils import timezone
from PIL import Image

from product.models.photo_inbox import PhotoAsset

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
MAX_ZIP_IMAGES = 5000
MAX_BROCHURE_PAGES = 150
MAX_OCR_PAGES = 15
MAX_OCR_ASSETS = 40
THUMB_SIZE = (420, 420)

STOPWORDS = {
    "THE", "AND", "FOR", "WITH", "FROM", "THIS", "THAT", "INCH", "MM", "PCS",
    "PIECE", "PIECES", "SET", "NEW", "MODEL", "SIZE", "TYPE", "USE", "USED",
    "HIGH", "LOW", "QUALITY", "HEAVY", "DUTY", "PRO", "PLUS", "PACK", "BOX",
    "KIT", "TOOL", "TOOLS", "ITEM", "CODE", "PRICE", "RATE", "MRP", "GST",
}


# --------------------------------------------------------------------------- #
# storage helpers
# --------------------------------------------------------------------------- #


def _safe_name(name: str, fallback: str = "photo.jpg") -> str:
    base = os.path.basename(name or "").strip() or fallback
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return base[:180] or fallback


def _thumbnail(data: bytes) -> tuple[bytes, str]:
    image = Image.open(io.BytesIO(data))
    if image.mode in ("RGBA", "P"):
        image = image.convert("RGB")
    image.thumbnail(THUMB_SIZE, Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=78, optimize=True)
    return buffer.getvalue(), "thumb.jpg"


def create_asset(
    data: bytes,
    original_name: str,
    *,
    source: str,
    kind: str = PhotoAsset.Kind.IMAGE,
    brochure_name: str = "",
    page_number: int | None = None,
    page_text: str = "",
    caption_text: str = "",
    folder_hint: str = "",
    position: int = 0,
    created_by=None,
) -> PhotoAsset:
    asset = PhotoAsset(
        original_name=original_name[:255],
        source=source,
        kind=kind,
        brochure_name=brochure_name[:255],
        page_number=page_number,
        page_text=page_text,
        caption_text=caption_text,
        folder_hint=folder_hint[:120],
        position=position,
        created_by=created_by,
    )

    suffix = os.path.splitext(original_name)[1].lower() or ".jpg"
    if suffix not in IMAGE_EXTENSIONS:
        suffix = ".jpg"
    if kind == PhotoAsset.Kind.PAGE:
        # Page renders are already JPEG bytes.
        suffix = ".jpg"

    asset.file.save(
        f"{hashlib.sha1(data).hexdigest()[:16]}{suffix}",
        ContentFile(data),
        save=False,
    )

    try:
        thumb_data, thumb_name = _thumbnail(data)
        asset.thumbnail.save(thumb_name, ContentFile(thumb_data), save=False)
    except Exception:
        # A corrupt image should still be visible/assignable for diagnosis.
        pass

    asset.save()
    return asset


# --------------------------------------------------------------------------- #
# product matching
# --------------------------------------------------------------------------- #


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def _name_tokens(value: str) -> set[str]:
    tokens = re.findall(r"[A-Z0-9]+", (value or "").upper())
    return {tok for tok in tokens if len(tok) >= 3 and tok not in STOPWORDS}


def product_index() -> dict:
    from product.models.product import Product

    products = list(
        Product.objects.select_related("brand")
        .only("id", "name", "supplier_code", "brand__name")
        .order_by("id")
    )
    by_code: dict[str, object] = {}
    by_name: dict[str, object] = {}
    for product in products:
        if product.supplier_code:
            by_code[_key(product.supplier_code)] = product
        by_name[_key(product.name)] = product
    brand_tokens: dict[str, set[str]] = {}
    for product in products:
        if product.brand_id:
            brand_tokens[product.brand.name] = _name_tokens(product.brand.name)
    return {
        "products": products,
        "by_code": by_code,
        "by_name": by_name,
        "brand_tokens": [
            (tokens, canonical)
            for canonical, tokens in brand_tokens.items()
            if tokens
        ],
    }


def _strip_photo_suffix(stem: str) -> str:
    return re.sub(r"(?:[-_ ]+\(?\d{1,3}\)?|\(\d{1,3}\))$", "", stem) or stem


def _suggestion(product, score: float, reason: str) -> dict:
    return {
        "id": product.id,
        "name": product.name,
        "brand": product.brand.name if product.brand_id else "",
        "score": round(min(score, 1.0), 2),
        "reason": reason,
    }


def suggest_for_filename(original_name: str, index: dict) -> list[dict]:
    """Suggest products from a filename without requiring any rename."""
    stem = os.path.splitext(os.path.basename(original_name))[0]
    stem = _strip_photo_suffix(stem)
    key = _key(stem)
    if not key:
        return []

    suggestions: dict[int, dict] = {}

    product = index["by_code"].get(key)
    if product is not None:
        suggestions[product.id] = _suggestion(product, 1.0, "exact item code")

    product = index["by_name"].get(key)
    if product is not None:
        suggestions[product.id] = _suggestion(product, 0.95, "exact item name")

    # Codes/names embedded in a filename (20234-front.jpg, taparia_20234.jpg).
    if not suggestions and len(key) >= 4:
        best = None
        for code_key, product in index["by_code"].items():
            if len(code_key) >= 4 and code_key in key:
                if best is None or len(code_key) > best[0]:
                    best = (len(code_key), product)
        if best:
            suggestions[best[1].id] = _suggestion(
                best[1], 0.9, "item code in filename"
            )

    if not suggestions and len(key) >= 6:
        best = None
        for name_key, product in index["by_name"].items():
            if len(name_key) >= 8 and name_key in key:
                if best is None or len(name_key) > best[0]:
                    best = (len(name_key), product)
        if best:
            suggestions[best[1].id] = _suggestion(
                best[1], 0.75, "item name in filename"
            )

    return sorted(suggestions.values(), key=lambda item: -item["score"])[:3]


def suggest_for_page(page_text: str, index: dict, limit: int = 5) -> list[dict]:
    """Suggest products from a brochure page's text layer."""
    if not page_text or not page_text.strip():
        return []

    page_tokens = _name_tokens(page_text)
    if not page_tokens:
        return []

    # Restrict to brands mentioned on the page when possible.  Whole-token
    # matching avoids "ACE" matching inside "SURFACE".
    brands_on_page = {
        canonical
        for tokens, canonical in index["brand_tokens"]
        if tokens <= page_tokens
    }

    candidates = index["products"]
    if brands_on_page:
        filtered = [
            product
            for product in candidates
            if product.brand_id and product.brand.name in brands_on_page
        ]
        if filtered:
            candidates = filtered

    scored: list[tuple[float, object, str]] = []
    for product in candidates:
        name_tokens = _name_tokens(product.name)
        if not name_tokens:
            continue

        overlap = page_tokens & name_tokens
        coverage = len(overlap) / len(name_tokens)
        model_hits = sum(
            1
            for token in overlap
            if any(char.isdigit() for char in token)
        )
        if coverage < 0.5 and model_hits == 0:
            continue

        score = coverage + min(model_hits, 3) * 0.12
        if brands_on_page and product.brand_id and product.brand.name in brands_on_page:
            score += 0.08

        reasons = [f"{len(overlap)}/{len(name_tokens)} name words"]
        if model_hits:
            reasons.append(f"{model_hits} model token(s)")
        if brands_on_page:
            reasons.append("brand on page")
        scored.append((min(score, 1.0), product, " · ".join(reasons)))

    scored.sort(key=lambda item: (-item[0], item[1].name))
    return [
        _suggestion(product, score, reason)
        for score, product, reason in scored[:limit]
    ]


# --------------------------------------------------------------------------- #
# ZIP / manual uploads
# --------------------------------------------------------------------------- #


def _asset_from_image(
    data: bytes,
    original_name: str,
    source: str,
    index: dict,
    *,
    kind: str = PhotoAsset.Kind.IMAGE,
    brochure_name: str = "",
    page_number: int | None = None,
    page_text: str = "",
    caption_text: str = "",
    folder_hint: str = "",
    position: int = 0,
    created_by=None,
    suggestions: list[dict] | None = None,
    ocr: bool = False,
) -> PhotoAsset | None:
    if not data:
        return None
    try:
        asset = create_asset(
            data,
            original_name,
            source=source,
            kind=kind,
            brochure_name=brochure_name,
            page_number=page_number,
            page_text=page_text,
            caption_text=caption_text,
            folder_hint=folder_hint,
            position=position,
            created_by=created_by,
        )
    except Exception:
        return None

    if suggestions is None:
        if source == PhotoAsset.Source.BROCHURE:
            suggestions = suggest_for_page(page_text, index)
        else:
            suggestions = suggest_for_filename(original_name, index)
            if not suggestions and folder_hint:
                # Folders named after the item code/item name (common when
                # someone groups 3-4 phone photos per product).
                suggestions = suggest_for_filename(folder_hint, index)
            if not suggestions and ocr:
                recognized = _ocr_png(data)
                if recognized:
                    page_text = recognized
                    asset.page_text = recognized
                    suggestions = suggest_for_page(recognized, index)

    asset.suggested_products = suggestions or []
    asset.status = (
        PhotoAsset.Status.SUGGESTED
        if asset.suggested_products
        else PhotoAsset.Status.UNASSIGNED
    )
    asset.save(
        update_fields=["suggested_products", "status", "page_text"]
    )

    return asset


def import_zip(data: bytes, filename: str, user=None, ocr: bool = False) -> dict:
    index = product_index()
    created = 0
    skipped = 0
    ocr_count = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = [
            info
            for info in archive.infolist()
            if not info.is_dir()
            and "__MACOSX" not in info.filename
            and not os.path.basename(info.filename).startswith(".")
            and os.path.splitext(info.filename)[1].lower() in IMAGE_EXTENSIONS
        ]
        for position, info in enumerate(members[:MAX_ZIP_IMAGES]):
            try:
                raw = archive.read(info)
            except (KeyError, zipfile.BadZipFile):
                skipped += 1
                continue
            parts = [
                part
                for part in os.path.dirname(info.filename).split("/")
                if part
            ]
            folder = parts[-1] if parts else ""
            use_ocr = ocr and ocr_count < MAX_OCR_ASSETS
            asset = _asset_from_image(
                raw,
                info.filename,
                PhotoAsset.Source.ZIP,
                index,
                folder_hint=folder,
                position=position,
                created_by=user,
                ocr=use_ocr,
            )
            if use_ocr and asset is not None and asset.page_text:
                ocr_count += 1
            if asset:
                created += 1
            else:
                skipped += 1

    return {
        "created": created,
        "skipped": skipped + max(0, len(members) - MAX_ZIP_IMAGES),
        "total_files": len(members),
        "ocr_used": ocr_count,
    }


def import_manual_files(files, user=None, ocr: bool = False) -> dict:
    index = product_index()
    created = 0
    skipped = 0
    ocr_count = 0
    for position, upload in enumerate(files):
        try:
            raw = upload.read()
        except Exception:
            skipped += 1
            continue
        use_ocr = ocr and ocr_count < MAX_OCR_ASSETS
        asset = _asset_from_image(
            raw,
            upload.name,
            PhotoAsset.Source.MANUAL,
            index,
            position=position,
            created_by=user,
            ocr=use_ocr,
        )
        if use_ocr and asset is not None and asset.page_text:
            ocr_count += 1
        if asset:
            created += 1
        else:
            skipped += 1
    return {
        "created": created,
        "skipped": skipped,
        "total_files": len(files),
        "ocr_used": ocr_count,
    }


# --------------------------------------------------------------------------- #
# Brochure PDFs
# --------------------------------------------------------------------------- #


def _ocr_png(png_bytes: bytes) -> str:
    """Best-effort OCR for scanned brochure pages (tesseract is optional)."""
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "6"],
            input=png_bytes,
            capture_output=True,
            timeout=25,
            check=False,
        )
        if result.returncode == 0:
            return result.stdout.decode("utf-8", errors="replace").strip()
    except Exception:
        pass
    return ""


def _caption_near(page, xref: int, words, margin: int = 70) -> str:
    """Collect text inside/just around an image on a brochure page."""
    import pymupdf

    try:
        rects = page.get_image_rects(xref)
    except Exception:
        return ""
    if not rects:
        return ""

    collected: dict[tuple[float, float, str], None] = {}
    for rect in rects:
        zone = pymupdf.Rect(
            rect.x0 - margin,
            rect.y0 - margin,
            rect.x1 + margin,
            rect.y1 + margin,
        )
        for word in words:
            try:
                word_rect = pymupdf.Rect(word[:4])
            except Exception:
                continue
            if zone.intersects(word_rect):
                collected[(round(word[1], 1), round(word[0], 1), word[4])] = None

    if not collected:
        return ""
    ordered = sorted(collected.keys(), key=lambda item: (item[0], item[1]))
    return " ".join(item[2] for item in ordered)[:2000]


def import_brochure(data: bytes, filename: str, user=None) -> dict:
    import pymupdf

    index = product_index()
    stem = os.path.splitext(os.path.basename(filename))[0][:160] or "brochure"
    doc = pymupdf.open(stream=data, filetype="pdf")
    if doc.needs_pass:
        doc.close()
        raise ValueError("This PDF is password protected. Remove the password first.")

    total_pages = doc.page_count
    page_count = min(total_pages, MAX_BROCHURE_PAGES)

    # Repeated images are usually logos/headers.  Count xref usage first.
    xref_pages: Counter = Counter()
    for page_index in range(page_count):
        for image in doc[page_index].get_images(full=True):
            xref_pages[image[0]] += 1

    created = 0
    page_assets = 0
    images = 0
    ocr_pages = 0
    seen_hashes: set[str] = set()

    for page_index in range(page_count):
        page = doc[page_index]
        page_number = page_index + 1
        text = page.get_text("text").strip()

        render = page.get_pixmap(dpi=110)
        page_jpeg = render.tobytes("jpeg", jpg_quality=78)

        if len(text) < 20 and ocr_pages < MAX_OCR_PAGES:
            text = _ocr_png(render.tobytes("png"))
            if text:
                ocr_pages += 1

        # Compute once per page; extracted images that have their own nearby
        # caption get a tighter, more accurate suggestion set.
        page_suggestions = suggest_for_page(text, index)
        page_words = page.get_text("words")

        page_asset = _asset_from_image(
            page_jpeg,
            f"{stem}-page-{page_number}.jpg",
            PhotoAsset.Source.BROCHURE,
            index,
            kind=PhotoAsset.Kind.PAGE,
            brochure_name=filename,
            page_number=page_number,
            page_text=text,
            position=page_number,
            created_by=user,
            suggestions=page_suggestions,
        )
        if page_asset:
            created += 1
            page_assets += 1

        seen_on_page: set[str] = set()
        for image_index, image in enumerate(page.get_images(full=True), start=1):
            xref = image[0]
            # Skip a logo repeated across the brochure.
            if page_count > 10 and xref_pages[xref] > max(3, page_count * 0.2):
                continue

            try:
                pixmap = pymupdf.Pixmap(doc, xref)
                if pixmap.n - pixmap.alpha >= 4:
                    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pixmap)
                width, height = pixmap.width, pixmap.height
                if width < 150 or height < 150:
                    continue
                ratio = width / max(height, 1)
                if ratio < 0.3 or ratio > 3.5:
                    continue
                raw = pixmap.tobytes("png")
            except Exception:
                continue

            digest = hashlib.sha1(raw).hexdigest()
            if digest in seen_hashes or digest in seen_on_page:
                continue
            seen_hashes.add(digest)
            seen_on_page.add(digest)

            caption = _caption_near(page, xref, page_words)
            image_suggestions = (
                suggest_for_page(caption, index)
                if len(caption) >= 8
                else page_suggestions
            )

            asset = _asset_from_image(
                raw,
                f"{stem}-p{page_number}-{image_index}.png",
                PhotoAsset.Source.BROCHURE,
                index,
                brochure_name=filename,
                page_number=page_number,
                page_text=text,
                caption_text=caption,
                position=image_index,
                created_by=user,
                suggestions=image_suggestions,
            )
            if asset:
                created += 1
                images += 1

    doc.close()
    return {
        "created": created,
        "pages": page_assets,
        "images": images,
        "ocr_pages": ocr_pages,
        "page_count": page_count,
        "truncated": total_pages > MAX_BROCHURE_PAGES,
    }


# --------------------------------------------------------------------------- #
# assignment
# --------------------------------------------------------------------------- #


def _delete_asset_image(asset: PhotoAsset) -> None:
    image = asset.product_image
    if image is None:
        return
    product = image.product
    if product.thumbnail_id == image.pk:
        replacement = product.images.exclude(pk=image.pk).order_by(
            "position", "id"
        ).first()
        product.thumbnail = replacement
        product.save(update_fields=["thumbnail"])
    image.delete()
    asset.product_image = None


def assign_asset(asset: PhotoAsset, product) -> bool:
    """Attach the asset's file to a product and mark it assigned."""
    from product.models.product import ProductImage

    _delete_asset_image(asset)

    next_position = (
        product.images.count()
    )
    image = ProductImage(
        product=product,
        alt_text=product.name,
        position=next_position,
        is_primary=next_position == 0,
    )
    filename = _safe_name(asset.original_name, "photo.jpg")
    data = asset.file.read()
    image.original.save(filename, ContentFile(data), save=True)

    if product.thumbnail_id is None:
        product.thumbnail = image
        product.save(update_fields=["thumbnail"])

    asset.assigned_product = product
    asset.product_image = image
    asset.status = PhotoAsset.Status.ASSIGNED
    asset.assigned_at = timezone.now()
    asset.save(
        update_fields=[
            "assigned_product",
            "product_image",
            "status",
            "assigned_at",
        ]
    )
    return True


def unassign_asset(asset: PhotoAsset) -> None:
    _delete_asset_image(asset)
    asset.assigned_product = None
    asset.product_image = None
    asset.assigned_at = None
    asset.status = (
        PhotoAsset.Status.SUGGESTED
        if asset.suggested_products
        else PhotoAsset.Status.UNASSIGNED
    )
    asset.save(
        update_fields=[
            "assigned_product",
            "product_image",
            "assigned_at",
            "status",
        ]
    )


def assign_assets(assets, product) -> int:
    count = 0
    for asset in assets:
        if assign_asset(asset, product):
            count += 1
    if count:
        from product.tasks.process_product_image import queue_image_processing

        queue_image_processing([product.pk])
    return count


def resuggest_assets(assets) -> int:
    """Re-run matching for assets staged before the catalogue existed."""
    index = product_index()
    updated = 0
    for asset in assets:
        if asset.status == PhotoAsset.Status.ASSIGNED:
            continue
        if asset.source == PhotoAsset.Source.BROCHURE:
            suggestions = suggest_for_page(asset.page_text, index)
        else:
            suggestions = suggest_for_filename(asset.original_name, index)
        asset.suggested_products = suggestions
        asset.status = (
            PhotoAsset.Status.SUGGESTED
            if suggestions
            else PhotoAsset.Status.UNASSIGNED
        )
        asset.save(update_fields=["suggested_products", "status"])
        updated += 1
    return updated


def accept_suggestions(assets, min_score: float = 0.9) -> dict:
    """Assign assets whose top suggestion is above the confidence threshold."""
    products = {}
    assigned = 0
    for asset in assets:
        if asset.status not in (
            PhotoAsset.Status.UNASSIGNED,
            PhotoAsset.Status.SUGGESTED,
        ):
            continue
        suggestions = asset.suggested_products or []
        if not suggestions:
            continue
        top = suggestions[0]
        if float(top.get("score", 0)) < min_score:
            continue

        product_id = top["id"]
        if product_id not in products:
            from product.models.product import Product

            products[product_id] = Product.objects.filter(pk=product_id).first()
        product = products[product_id]
        if product is None:
            continue
        assign_asset(asset, product)
        assigned += 1

    if products:
        from product.tasks.process_product_image import queue_image_processing

        queue_image_processing(list(products))
    return {"assigned": assigned}
