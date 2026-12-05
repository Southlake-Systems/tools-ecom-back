"""Parse supplier stock reports into staged, de-duplicated product rows.

The vendor file is a plain "Stock Report" with a title block, a header row and
roughly 15k item rows.  Rows can repeat the same item code (multiple batches or
rates), so the importer groups by item code first and falls back to the item
name when the code column contains a description instead of a real code.
"""

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from brands.models import Brand
from .brands import BrandMatcher, candidate_prefix, is_review_candidate

MAX_CODE_LENGTH = 60


class SupplierFileError(ValueError):
    pass


def clean_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def parse_decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None

    text = str(value).strip().replace(",", "").replace("₹", "")
    text = re.sub(r"[^0-9.\-]", "", text)
    if not text or text in {"-", ".", "-."}:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def normalize_code(value: str) -> str:
    """Canonical code used for grouping (punctuation/space insensitive)."""
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def normalize_name(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").upper()).strip()


def is_valid_code(code: str, name: str) -> bool:
    code = clean_text(code)
    if not code:
        return False
    if set(code) <= {"-", "_", ".", "/"}:
        return False
    if len(code) > MAX_CODE_LENGTH:
        return False
    if code.upper() == clean_text(name).upper():
        return False
    # The supplier sometimes puts the description in the code column.
    if " " in code and len(code) > 12:
        return False
    if len(code.split()) > 4:
        return False
    if code.isalpha() and len(code) > 24:
        return False
    return True


def _normalise_header(value) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


CODE_HEADERS = {"itemcode", "code", "sku", "partno", "partnumber", "itemno"}
NAME_HEADERS = {
    "itemname",
    "item",
    "name",
    "product",
    "productname",
    "description",
    "itemdescription",
    "particulars",
}
QTY_HEADERS = {
    "quantity",
    "qty",
    "stock",
    "stockqty",
    "closingstock",
    "balance",
    "balanceqty",
}
RATE_HEADERS = {
    "srate",
    "rate",
    "salrate",
    "salesrate",
    "sellingrate",
    "price",
    "mrp",
    "sp",
}


def _find_header(rows: list[list]) -> tuple[int, dict[str, int]]:
    for index, row in enumerate(rows[:50]):
        mapping: dict[str, int] = {}
        for col, value in enumerate(row):
            key = _normalise_header(value)
            if key in CODE_HEADERS and "code" not in mapping:
                mapping["code"] = col
            elif key in NAME_HEADERS and "name" not in mapping:
                mapping["name"] = col
            elif key in QTY_HEADERS and "quantity" not in mapping:
                mapping["quantity"] = col
            elif key in RATE_HEADERS and "rate" not in mapping:
                mapping["rate"] = col

        if "name" in mapping and ("code" in mapping or "quantity" in mapping):
            return index, mapping

    raise SupplierFileError(
        "Could not find a header row. Expected columns such as "
        "'Item Code', 'Item Name', 'Quantity' and 'SRate'."
    )


def _read_rows(file_obj, filename: str) -> list[list]:
    lower = filename.lower()
    if lower.endswith(".csv"):
        raw = file_obj.read()
        if isinstance(raw, bytes):
            for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                text = raw.decode("utf-8", errors="replace")
        else:
            text = raw
        return list(csv.reader(io.StringIO(text)))

    if lower.endswith((".xlsx", ".xlsm")):
        try:
            import openpyxl
        except ImportError as exc:  # pragma: no cover
            raise SupplierFileError("openpyxl is required to read .xlsx files") from exc

        workbook = openpyxl.load_workbook(
            file_obj, read_only=True, data_only=True
        )
        try:
            sheet = workbook.active
            return [list(row) for row in sheet.iter_rows(values_only=True)]
        finally:
            workbook.close()

    raise SupplierFileError("Upload an .xlsx or .csv stock report.")


@dataclass
class ParsedRow:
    row_number: int
    row_numbers: list[int]
    item_code: str
    item_name: str
    group_key: str
    quantity: Decimal
    rate: Decimal | None
    rate_min: Decimal | None
    rate_max: Decimal | None
    rate_values: list[str] = field(default_factory=list)
    source_rows: int = 1
    brand_id: int | None = None
    brand_name: str = ""
    brand_alias: str = ""
    brand_candidate: str = ""
    brand_confidence: Decimal = Decimal("0")
    brand_source: str = ""
    status: str = "unbranded"
    issues: list[str] = field(default_factory=list)


def _pick(values: list[str], fallback: str) -> str:
    counter = Counter(v for v in values if v)
    if not counter:
        return fallback
    highest = max(counter.values())
    candidates = [value for value, count in counter.items() if count == highest]
    return max(candidates, key=len)


def _pick_rate(rates: list[Decimal]) -> Decimal | None:
    if not rates:
        return None
    positive = [rate for rate in rates if rate > 0]
    pool = positive or rates
    counter = Counter(pool)
    highest = max(counter.values())
    return max(rate for rate, count in counter.items() if count == highest)


def parse_stock_report(file_obj, filename: str) -> tuple[list[ParsedRow], dict]:
    """Parse and group a supplier stock report.

    Returns the staged rows plus a metadata/summary dictionary.
    """
    raw_rows = _read_rows(file_obj, filename)
    header_index, columns = _find_header(raw_rows)

    groups: dict[str, dict] = {}
    total_rows = 0
    valid_rows = 0

    for offset, raw in enumerate(raw_rows[header_index + 1 :]):
        row_number = header_index + 2 + offset
        total_rows += 1

        def cell(field_name):
            col = columns.get(field_name)
            if col is None or col >= len(raw):
                return None
            return raw[col]

        name = clean_text(cell("name"))[:300]
        if not name or set(name) <= {"-", "_"}:
            continue
        if _normalise_header(name) in NAME_HEADERS:
            continue
        if name.lower().startswith(("created ", "generated ", "total", "grand total")):
            continue

        qty = parse_decimal(cell("quantity"))
        rate = parse_decimal(cell("rate"))
        if qty is None and rate is None:
            continue

        qty = qty if qty is not None else Decimal("0")
        raw_code = clean_text(cell("code"))
        valid_code = is_valid_code(raw_code, name)
        if valid_code:
            code = raw_code
            group_key = f"code:{normalize_code(code)}"
        else:
            code = ""
            group_key = f"name:{normalize_name(name)}"

        valid_rows += 1
        if group_key not in groups:
            groups[group_key] = {
                "row_number": row_number,
                "row_numbers": [row_number],
                "code_values": [code] if code else [],
                "name_values": [name],
                "quantity": qty,
                "rates": [rate] if rate is not None else [],
                "invalid_code": bool(raw_code) and not valid_code,
                "source_rows": 1,
            }
        else:
            group = groups[group_key]
            group["row_numbers"].append(row_number)
            if code:
                group["code_values"].append(code)
            group["name_values"].append(name)
            group["quantity"] += qty
            if rate is not None:
                group["rates"].append(rate)
            group["source_rows"] += 1

    matcher = BrandMatcher()
    parsed: list[ParsedRow] = []
    skipped_rows = total_rows - valid_rows

    for group_key, group in groups.items():
        name = _pick(group["name_values"], "")
        code = _pick(group["code_values"], "")
        rates = group["rates"]
        rate = _pick_rate(rates)
        issues: list[str] = []

        if group["source_rows"] > 1:
            issues.append(f"merged {group['source_rows']} rows")
        if rates and min(rates) != max(rates):
            issues.append(
                f"rate varies {min(rates):g}–{max(rates):g}"
            )
        if rate is None or rate <= 0:
            issues.append("missing price")
        if group["quantity"] < 0:
            issues.append("negative stock will be clamped to 0")
        if group["invalid_code"]:
            issues.append("item code column held a description; matched by name")

        brand, alias, confidence, source = matcher.match(name)
        if brand is not None:
            brand_id = brand.pk
            brand_name = brand.name
            candidate = brand.name
            confidence_dec = Decimal(str(confidence))
            if confidence < 0.7:
                issues.append("brand matched mid-name; review")
        else:
            brand_id = None
            brand_name = ""
            candidate = candidate_prefix(name)
            confidence_dec = Decimal("0")

        if brand is None:
            status = "unbranded"
        elif rate is None or rate <= 0:
            status = "no_price"
        else:
            status = "ready"

        parsed.append(
            ParsedRow(
                row_number=group["row_number"],
                row_numbers=sorted(group["row_numbers"]),
                item_code=code,
                item_name=name,
                group_key=group_key,
                quantity=group["quantity"],
                rate=rate,
                rate_min=min(rates) if rates else None,
                rate_max=max(rates) if rates else None,
                rate_values=sorted({f"{r:g}" for r in rates})[:10],
                source_rows=group["source_rows"],
                brand_id=brand_id,
                brand_name=brand_name,
                brand_alias=alias,
                brand_candidate=candidate,
                brand_confidence=confidence_dec,
                brand_source=source,
                status=status,
                issues=issues,
            )
        )

    meta = {
        "header_row": header_index + 1,
        "columns": columns,
        "total_rows": total_rows,
        "valid_rows": valid_rows,
        "skipped_rows": skipped_rows,
        "product_count": len(parsed),
        "duplicate_rows": max(valid_rows - len(parsed), 0),
    }
    return parsed, meta


def stage_job(job) -> dict:
    """Parse a CatalogImportJob file into CatalogImportRow records."""
    from django.db import transaction
    from django.utils import timezone

    from product.models.catalog_import import CatalogImportJob, CatalogImportRow

    CatalogImportJob.objects.filter(pk=job.pk).update(
        status=CatalogImportJob.Status.PARSING,
        started_at=timezone.now(),
        errors=[],
    )

    try:
        with job.file.open("rb") as fh:
            parsed, meta = parse_stock_report(fh, job.original_name)

        rows = [
            CatalogImportRow(
                job=job,
                row_number=item.row_number,
                row_numbers=item.row_numbers,
                item_code=item.item_code,
                item_name=item.item_name,
                group_key=item.group_key,
                source_rows=item.source_rows,
                quantity=item.quantity,
                rate=item.rate,
                rate_min=item.rate_min,
                rate_max=item.rate_max,
                rate_values=item.rate_values,
                brand_id=item.brand_id,
                brand_name=item.brand_name,
                brand_alias=item.brand_alias,
                brand_candidate=item.brand_candidate,
                brand_confidence=item.brand_confidence,
                brand_source=item.brand_source,
                status=item.status,
                issues=item.issues,
            )
            for item in parsed
        ]

        with transaction.atomic():
            job.rows.all().delete()
            CatalogImportRow.objects.bulk_create(rows, batch_size=1000)

            brand_counter = Counter(
                item.brand_name or "Unbranded" for item in parsed
            )
            brand_summary = [
                {"brand": name, "count": count}
                for name, count in brand_counter.most_common()
            ]

            unmatched_counter: Counter = Counter()
            samples: dict[str, list[str]] = {}
            for item in parsed:
                if item.brand_name:
                    continue
                key = item.brand_candidate or "UNKNOWN"
                if not is_review_candidate(key):
                    continue
                unmatched_counter[key] += 1
                samples.setdefault(key, [])
                if len(samples[key]) < 3:
                    samples[key].append(item.item_name)

            unmatched = [
                {
                    "candidate": name,
                    "count": count,
                    "samples": samples.get(name, []),
                }
                for name, count in unmatched_counter.most_common(50)
            ]

            job.status = CatalogImportJob.Status.PREVIEW
            job.total_rows = meta["total_rows"]
            job.valid_rows = meta["valid_rows"]
            job.skipped_rows = meta["skipped_rows"]
            job.product_count = len(parsed)
            job.duplicate_rows = meta["duplicate_rows"]
            job.branded_count = sum(1 for item in parsed if item.brand_name)
            job.unbranded_count = sum(1 for item in parsed if not item.brand_name)
            job.missing_price_count = sum(
                1 for item in parsed if item.rate is None or item.rate <= 0
            )
            job.stats = meta
            job.brand_summary = brand_summary
            job.unmatched_brands = unmatched
            job.completed_at = timezone.now()
            job.save()

        return {"job": job, "rows": parsed, "meta": meta}

    except Exception as exc:
        CatalogImportJob.objects.filter(pk=job.pk).update(
            status=CatalogImportJob.Status.FAILED,
            errors=[{"error": str(exc)}],
            completed_at=timezone.now(),
        )
        raise


def assign_brand(job, candidate: str, brand: Brand) -> int:
    """Assign a brand to every staged row with the given unmatched prefix."""
    from product.models.catalog_import import CatalogImportRow

    rows = job.rows.filter(brand__isnull=True, brand_candidate__iexact=candidate)
    updated = 0
    for row in rows.iterator():
        row.brand = brand
        row.brand_name = brand.name
        row.brand_source = "manual"
        row.brand_confidence = Decimal("1.00")
        if row.rate is None or row.rate <= 0:
            row.status = CatalogImportRow.Status.NO_PRICE
        else:
            row.status = CatalogImportRow.Status.READY
        row.save(
            update_fields=[
                "brand",
                "brand_name",
                "brand_source",
                "brand_confidence",
                "status",
            ]
        )
        updated += 1
    return updated
