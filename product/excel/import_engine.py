import re
from contextlib import nullcontext
from decimal import Decimal, InvalidOperation

import pandas as pd
from django.db import transaction

from brands.models import Brand
from ..models.product import Product, ProductPrice, Specifications, Features
from ..models.category import Category
from ..models.import_job import ImportJob


class ImportFileError(ValueError):
    """The uploaded spreadsheet cannot be imported as-is."""


class RowError(ValueError):
    """One row has a problem that should be reported without failing the file."""


# Column headers are matched case-insensitively so a sheet with "Name" or
# "MRP" works exactly like the lower-case template.
BASE_FIELDS = {
    "name",
    "brand",
    "description",
    "model_number",
    "stock",
    "warranty",
    "sku",
    "supplier_code",
    "hsn_code",
    "gst_rate",
    "price_includes_tax",
    "weight_grams",
    "length_cm",
    "width_cm",
    "height_cm",
    "is_active",
    "low_stock_threshold",
    "category",
    "mrp",
    "selling_price",
    "discount_rate",
}

PRODUCT_FIELDS = {
    "name",
    "description",
    "model_number",
    "stock",
    "warranty",
    "sku",
    "supplier_code",
    "hsn_code",
    "gst_rate",
    "price_includes_tax",
    "weight_grams",
    "length_cm",
    "width_cm",
    "height_cm",
    "is_active",
    "low_stock_threshold",
}

REQUIRED_COLUMNS = ("name", "brand")

INT_FIELDS = {
    "stock": "Stock",
    "low_stock_threshold": "Low stock threshold",
    "weight_grams": "Weight (grams)",
}

DECIMAL_FIELDS = {
    "length_cm": "Length (cm)",
    "width_cm": "Width (cm)",
    "height_cm": "Height (cm)",
    "gst_rate": "GST rate",
}

TEXT_LIMITS = {
    "name": 300,
    "description": 300,
    "model_number": 200,
    "warranty": 100,
    "sku": 64,
    "supplier_code": 64,
    "hsn_code": 8,
}


def _clean(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            return None
    return value


def _clean_bool(value, default=True):
    value = _clean(value)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "y")


def _as_int(value, label):
    value = _clean(value)
    if value is None:
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        raise RowError(f"{label} must be a number (got “{value}”)")
    if not number.is_integer():
        raise RowError(f"{label} must be a whole number (got “{value}”)")
    if number < 0:
        raise RowError(f"{label} cannot be negative")
    return int(number)


def _as_decimal(value, label, minimum=0, maximum=None):
    value = _clean(value)
    if value is None:
        return None
    raw = str(value).replace(",", "").replace("₹", "").strip()
    try:
        number = Decimal(raw)
    except (InvalidOperation, TypeError, ValueError):
        raise RowError(f"{label} must be a number (got “{value}”)")
    if number < minimum:
        raise RowError(f"{label} cannot be below {minimum}")
    if maximum is not None and number > maximum:
        raise RowError(f"{label} cannot be above {maximum}")
    return number.quantize(Decimal("0.01"))


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Make headers case-insensitive and keep specification/feature columns."""
    renamed = {}

    for column in df.columns:
        raw = str(column).replace("\ufeff", "").strip()
        lower = raw.lower()

        if lower in BASE_FIELDS:
            renamed[column] = lower
            continue

        if lower.startswith("specification/") or lower.startswith("feature/"):
            prefix, _, label = raw.partition("/")
            label = label.strip()
            if label:
                renamed[column] = f"{prefix.lower()}/{label}"

    df = df.rename(columns=renamed)
    final_columns = [str(column) for column in df.columns]
    duplicates = {
        column for column in final_columns if final_columns.count(column) > 1
    }
    if duplicates:
        raise ImportFileError(
            "The file has duplicate columns after matching headers: "
            + ", ".join(sorted(duplicates))
        )

    return df


def parse_file(file_obj, filename: str) -> pd.DataFrame:
    name = filename.lower()
    try:
        if name.endswith(".csv"):
            df = pd.read_csv(file_obj)
        else:
            df = pd.read_excel(file_obj)
    except Exception as exc:
        raise ImportFileError(f"Could not read the file: {exc}")

    df.columns = [str(col).replace("\ufeff", "").strip() for col in df.columns]
    df = normalize_columns(df)
    df = df.dropna(how="all")

    missing = [column for column in REQUIRED_COLUMNS if column not in df.columns]
    if missing:
        raise ImportFileError(
            "The file needs a “name” and “brand” column. Missing: "
            + ", ".join(missing)
            + ". Download the template and keep its header row."
        )

    return df


def _category_names(value) -> list[str]:
    value = _clean(value)
    if value is None:
        return []
    return [
        part.strip()[:100]
        for part in re.split(r"[,;|]", str(value))
        if part.strip()
    ]


def _price_data(row) -> dict | None:
    """Build a complete price row from whichever price columns are filled.

    Staff often fill only MRP or only the selling price.  Guessing the missing
    side (and deriving the discount) prevents products from being imported
    with a zero price.
    """
    mrp = _as_decimal(row.get("mrp"), "MRP")
    selling = _as_decimal(row.get("selling_price"), "Selling price")
    discount = _as_decimal(row.get("discount_rate"), "Discount %", maximum=100)

    if mrp is None and selling is None and discount is None:
        return None

    if mrp is None and selling is not None:
        mrp = selling
    if selling is None:
        if discount is not None and mrp and mrp > 0:
            selling = (mrp * (Decimal("1") - discount / Decimal("100"))).quantize(
                Decimal("0.01")
            )
        else:
            selling = mrp if mrp is not None else Decimal("0")

    if discount is None:
        if mrp and mrp > 0:
            discount = ((mrp - selling) / mrp * Decimal("100")).quantize(
                Decimal("0.01")
            )
        else:
            discount = Decimal("0.00")

    if discount < 0:
        discount = Decimal("0.00")
    if discount > 100:
        discount = Decimal("100.00")

    return {"mrp": mrp or Decimal("0"), "selling_price": selling, "discount_rate": discount}


def process_row(
    row,
    row_number: int,
    brand_cache: dict,
    columns,
    dry_run: bool = False,
    created_brands: set | None = None,
) -> dict:
    name = _clean(row.get("name"))
    brand_name = _clean(row.get("brand"))

    if not name:
        return {
            "row": row_number,
            "status": "error",
            "product_id": None,
            "name": None,
            "error": "Product name is required",
        }

    if not brand_name:
        return {
            "row": row_number,
            "status": "error",
            "product_id": None,
            "name": name,
            "error": "Brand is required",
        }

    cache_key = None

    try:
        sp = transaction.savepoint()

        name = str(name)[: TEXT_LIMITS["name"]]
        brand_name = str(brand_name).strip()[:100]

        # Brand — get or auto-create (case-insensitive)
        cache_key = brand_name.lower()
        if cache_key not in brand_cache:
            brand, brand_created = Brand.objects.get_or_create(
                name__iexact=brand_name,
                defaults={"name": brand_name},
            )
            if brand_created and created_brands is not None:
                created_brands.add(brand.name)
            brand_cache[cache_key] = brand
        brand = brand_cache[cache_key]

        # Upsert product.  SKU is the stable identity: re-importing a file must
        # update the existing row instead of trying to create a duplicate SKU.
        sku = _clean(row.get("sku"))
        sku = str(sku).strip()[: TEXT_LIMITS["sku"]] if sku else None
        existing = None
        if sku:
            existing = Product.objects.filter(sku__iexact=sku).first()
        if existing is None:
            existing = Product.objects.filter(name__iexact=name, brand=brand).first()
        action = "updated" if existing else "created"

        product_data: dict = {"brand": brand}
        for field in PRODUCT_FIELDS:
            if field not in row or field == "name":
                continue

            raw = row.get(field)
            if field in ("price_includes_tax", "is_active"):
                value = _clean_bool(raw, default=True)
            elif field in INT_FIELDS:
                value = _as_int(raw, INT_FIELDS[field])
            elif field in DECIMAL_FIELDS:
                value = _as_decimal(raw, DECIMAL_FIELDS[field])
            else:
                value = _clean(raw)

            if value is None:
                continue

            if field in TEXT_LIMITS:
                value = str(value)[: TEXT_LIMITS[field]]
            elif isinstance(value, str):
                value = value.strip()

            product_data[field] = value

        if existing:
            for field, value in product_data.items():
                setattr(existing, field, value)
            existing.name = name
            existing.save()
            product = existing
            # Clear old specs and features to recreate them fresh
            product.specification.all().delete()
            product.features.all().delete()
        else:
            product_data["name"] = name
            product = Product.objects.create(**product_data)

        # Category: one or more names, comma/semicolon/pipe separated.  When
        # the column is filled the imported list replaces the old one so
        # re-importing a corrected sheet does not pile up categories.
        category_names = _category_names(row.get("category"))
        if category_names:
            categories = []
            for category_name in category_names[:10]:
                category, _ = Category.objects.get_or_create(
                    name__iexact=category_name,
                    defaults={"name": category_name},
                )
                categories.append(category)
            product.categories.set(categories)

        # Price
        price_data = _price_data(row)
        if price_data is not None:
            ProductPrice.objects.update_or_create(
                product=product,
                defaults=price_data,
            )

        # Specifications
        for column in columns:
            if str(column).startswith("specification/"):
                spec_name = str(column).replace("specification/", "").strip()[:200]
                spec_value = _clean(row.get(column))
                if spec_value:
                    Specifications.objects.create(
                        product=product,
                        name=spec_name,
                        spec=str(spec_value)[:200],
                    )

        # Features
        for column in columns:
            if str(column).startswith("feature/"):
                feature_name = str(column).replace("feature/", "").strip()[:200]
                feature_value = _clean(row.get(column))
                if feature_value:
                    Features.objects.create(product=product, name=feature_name)

        if dry_run:
            transaction.savepoint_rollback(sp)
            # The brand may have been created inside the rolled-back savepoint.
            # Never keep a rolled-back instance in the cache.
            brand_cache.pop(cache_key, None)
            return {
                "row": row_number,
                "status": action,
                "product_id": None,
                "name": name,
                "brand": brand_name,
                "sku": sku,
                "error": None,
            }

        transaction.savepoint_commit(sp)
        return {
            "row": row_number,
            "status": action,
            "product_id": product.pk,
            "name": name,
            "brand": brand_name,
            "sku": product.sku,
            "error": None,
        }

    except RowError as exc:
        try:
            transaction.savepoint_rollback(sp)
        except Exception:
            pass
        if cache_key:
            # The brand may have been created inside the rolled-back savepoint;
            # never reuse that instance for the next row.
            brand_cache.pop(cache_key, None)
        return {
            "row": row_number,
            "status": "error",
            "product_id": None,
            "name": str(name)[:300] if name else None,
            "error": str(exc),
        }

    except Exception as exc:
        try:
            transaction.savepoint_rollback(sp)
        except Exception:
            pass
        if cache_key:
            brand_cache.pop(cache_key, None)
        return {
            "row": row_number,
            "status": "error",
            "product_id": None,
            "name": str(name)[:300] if name else None,
            "error": str(exc),
        }


def run_import(df: pd.DataFrame, job=None, dry_run: bool = False) -> dict:
    columns = list(df.columns)
    brand_cache: dict = {}
    results = []
    errors = []
    created = updated = failed = 0
    created_brands: set = set()

    missing = [column for column in REQUIRED_COLUMNS if column not in columns]
    if missing:
        raise ImportFileError(
            "The file needs a “name” and “brand” column. Missing: "
            + ", ".join(missing)
        )

    total = len(df)

    # process_row rolls each row back to a savepoint for a dry run.  A savepoint
    # only exists inside a transaction, so without this outer atomic block a
    # dry run under autocommit silently kept every row it created.
    run_context = transaction.atomic() if dry_run else nullcontext()

    with run_context:
        for position, (_, row) in enumerate(df.iterrows()):
            row_number = position + 2  # 1-indexed + header row
            outcome = process_row(
                row,
                row_number,
                brand_cache,
                columns,
                dry_run=dry_run,
                created_brands=created_brands,
            )

            if outcome["status"] == "created":
                created += 1
                results.append(outcome)
            elif outcome["status"] == "updated":
                updated += 1
                results.append(outcome)
            else:
                failed += 1
                errors.append({"row": outcome["row"], "error": outcome["error"]})

            # Update job progress every 10 rows
            if job is not None and (position + 1) % 10 == 0:
                ImportJob.objects.filter(pk=job.pk).update(
                    rows_processed=position + 1
                )

    if job is not None:
        ImportJob.objects.filter(pk=job.pk).update(rows_processed=total)

    return {
        "created": created,
        "updated": updated,
        "failed": failed,
        "results": results,
        "errors": errors,
        "new_brands": sorted(created_brands),
    }
