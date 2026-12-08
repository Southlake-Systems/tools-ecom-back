import os
from io import BytesIO

import openpyxl
from django.core.files.base import File as DjangoFile
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models.import_job import ImportJob
from ..serializers.import_job_serializer import (
    ImportJobDetailSerializer,
    ImportJobListSerializer,
)
from ..tasks.run_import_job import run_import_job


ALLOWED_EXTENSIONS = (".xlsx", ".xls", ".csv")
MAX_SPREADSHEET_BYTES = 20 * 1024 * 1024
MAX_IMAGE_ZIP_BYTES = 200 * 1024 * 1024

TEMPLATE_HEADERS = [
    "name",
    "brand",
    "description",
    "model_number",
    "sku",
    "supplier_code",
    "stock",
    "category",
    "warranty",
    "mrp",
    "selling_price",
    "discount_rate",
    "hsn_code",
    "gst_rate",
    "price_includes_tax",
    "weight_grams",
    "length_cm",
    "width_cm",
    "height_cm",
    "is_active",
    "low_stock_threshold",
    "specification/Weight",
    "specification/Power",
    "specification/Voltage",
    "feature/Portable",
    "feature/Waterproof",
]

TEMPLATE_EXAMPLE_ROW = [
    "Drill Pro 3000",
    "Bosch",
    "Professional drill for heavy-duty use",
    "DP-3000",
    "BOSCH-DP-3000",
    "BOS-DP3000",
    100,
    "Power Tools",
    "1 Year",
    2999.00,
    2499.00,
    16.7,
    "8467",
    18,
    "TRUE",
    1500,
    35,
    10,
    25,
    "TRUE",
    5,
    "1.5kg",
    "500W",
    "220V",
    "Yes",
    "",
]

# Column guide shown on the template's second sheet.  Keeping it next to the
# data sheet means staff always have the contract at hand.
COLUMN_GUIDE = [
    ("name", "Required", "Product title shown in the shop."),
    ("brand", "Required", "Brand name. A new brand is created automatically if it does not exist."),
    ("description", "Optional", "Short selling description (max 300 characters)."),
    ("model_number", "Optional", "Manufacturer model number."),
    ("sku", "Optional", "Unique internal code. Leave blank to auto-generate. Used to update an existing product."),
    ("supplier_code", "Optional", "The stockist's item code. Photos can be named after this code too."),
    ("stock", "Optional", "Units available. Whole number, 0 or more."),
    ("category", "Optional", "One or more categories separated by commas. Existing categories are replaced."),
    ("warranty", "Optional", "e.g. 6 Months, 1 Year."),
    ("mrp", "Optional", "Maximum retail price. If selling_price is blank it is used as the selling price."),
    ("selling_price", "Optional", "Actual selling price. If blank, MRP is used."),
    ("discount_rate", "Optional", "Percent off MRP. Calculated automatically when left blank."),
    ("hsn_code", "Optional", "GST HSN code, up to 8 characters."),
    ("gst_rate", "Optional", "GST percentage, 0 to 100. Defaults to 18."),
    ("price_includes_tax", "Optional", "TRUE/FALSE. Defaults to TRUE."),
    ("weight_grams", "Optional", "Shipping weight in grams."),
    ("length_cm", "Optional", "Package length in cm."),
    ("width_cm", "Optional", "Package width in cm."),
    ("height_cm", "Optional", "Package height in cm."),
    ("is_active", "Optional", "TRUE to publish, FALSE to save as draft. Defaults to TRUE."),
    ("low_stock_threshold", "Optional", "Alert when stock falls to this number. Defaults to 5."),
    ("specification/<Label>", "Optional", "One column per specification, e.g. specification/Power → 500W."),
    ("feature/<Label>", "Optional", "One column per feature, e.g. feature/Portable → Yes."),
]

PHOTO_GUIDE = [
    "Photos are optional. Upload a ZIP of images with your spreadsheet.",
    "Name each image after the SKU, supplier code, model number or product name.",
    "Example: BOSCH-DP-3000.jpg, or BOSCH-DP-3000-2.jpg for a second photo.",
    "Existing product photos are never overwritten on re-import.",
]


def _queue_job(job: ImportJob) -> None:
    """Queue the job and fail loudly if the background worker is unreachable."""
    try:
        run_import_job.delay(job.pk)
    except Exception as exc:
        job.status = ImportJob.Status.FAILED
        job.errors = [
            {
                "error": (
                    "The import could not be queued because the background "
                    f"worker is unavailable ({exc})."
                )
            }
        ]
        job.save(update_fields=["status", "errors"])
        raise


class BulkUploadV2(APIView):
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        file = request.FILES.get("file")
        image_zip = request.FILES.get("images")

        if not file:
            return Response(
                {"success": False, "message": "Excel file is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not any(file.name.lower().endswith(ext) for ext in ALLOWED_EXTENSIONS):
            return Response(
                {
                    "success": False,
                    "message": f"Unsupported file type. Allowed: {', '.join(ALLOWED_EXTENSIONS)}",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if file.size > MAX_SPREADSHEET_BYTES:
            return Response(
                {
                    "success": False,
                    "message": "The spreadsheet is larger than 20MB. Split it into smaller files.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if image_zip is not None:
            if not image_zip.name.lower().endswith(".zip"):
                return Response(
                    {
                        "success": False,
                        "message": "Photos must be uploaded as a .zip file.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if image_zip.size > MAX_IMAGE_ZIP_BYTES:
                return Response(
                    {
                        "success": False,
                        "message": "The photos ZIP is larger than 200MB.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        dry_run_param = request.data.get("dry_run", "false")
        dry_run = str(dry_run_param).lower() in ("true", "1", "yes")

        job = ImportJob.objects.create(
            file=file,
            image_zip=image_zip,
            original_name=file.name,
            dry_run=dry_run,
            status=ImportJob.Status.PENDING,
        )

        try:
            _queue_job(job)
        except Exception:
            return Response(
                {
                    "success": False,
                    "job_id": job.pk,
                    "message": (
                        "The file was saved but the background worker is not "
                        "running, so the import could not start."
                    ),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {
                "job_id": job.pk,
                "status": job.status,
                "dry_run": dry_run,
                "preview": dry_run,
                "message": (
                    "Preview queued. Nothing is saved until you confirm."
                    if dry_run
                    else "Import queued."
                ),
            },
            status=status.HTTP_202_ACCEPTED,
        )


class ImportJobCommitView(APIView):
    """Turn a finished preview into a real import, without re-uploading."""

    def post(self, request, pk):
        source = get_object_or_404(ImportJob, pk=pk)

        if source.committed_job_id:
            return Response(
                {
                    "job_id": source.committed_job_id,
                    "already_committed": True,
                    "message": (
                        f"This preview was already imported as job "
                        f"#{source.committed_job_id}."
                    ),
                },
                status=status.HTTP_200_OK,
            )
        if not source.dry_run:
            return Response(
                {"message": "This job was already a live import."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if source.status != ImportJob.Status.DONE:
            return Response(
                {"message": "Wait for the preview to finish before confirming."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if source.failed_count and source.failed_count >= source.total_rows:
            return Response(
                {
                    "message": (
                        "All rows failed validation. Fix the file and upload it "
                        "again before confirming."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        job = ImportJob(
            original_name=source.original_name,
            dry_run=False,
            status=ImportJob.Status.PENDING,
        )

        # Copy the stored files so history for the preview stays complete even
        # if an import file is later cleaned up.
        with source.file.open("rb") as fh:
            job.file.save(
                os.path.basename(source.file.name),
                DjangoFile(fh),
                save=False,
            )
        if source.image_zip:
            with source.image_zip.open("rb") as fh:
                job.image_zip.save(
                    os.path.basename(source.image_zip.name),
                    DjangoFile(fh),
                    save=False,
                )
        job.save()

        try:
            _queue_job(job)
        except Exception:
            return Response(
                {
                    "success": False,
                    "job_id": job.pk,
                    "message": "The background worker is not running.",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        source.committed_job_id = job.pk
        source.save(update_fields=["committed_job_id"])

        return Response(
            {
                "job_id": job.pk,
                "status": job.status,
                "message": "Import queued.",
            },
            status=status.HTTP_202_ACCEPTED,
        )


class BulkUploadTemplate(APIView):

    def get(self, request):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Products"
        ws.append(TEMPLATE_HEADERS)
        ws.append(TEMPLATE_EXAMPLE_ROW)

        # Make the sheet pleasant to fill in.
        header_fill = PatternFill("solid", fgColor="005BAE")
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
        ws.freeze_panes = "A2"
        for index, header in enumerate(TEMPLATE_HEADERS, start=1):
            width = 36 if header.startswith(("specification/", "feature/")) else max(
                12, min(28, len(header) + 4)
            )
            ws.column_dimensions[get_column_letter(index)].width = width
        ws.row_dimensions[2].height = 22

        guide = wb.create_sheet("How to fill this in")
        guide.append(["Column", "Required?", "Notes"])
        for cell in guide[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
        for row in COLUMN_GUIDE:
            guide.append(list(row))
        guide.append([])
        guide.append(["Photos (optional ZIP)", "", ""])
        for line in PHOTO_GUIDE:
            guide.append([line])
        guide.column_dimensions["A"].width = 34
        guide.column_dimensions["B"].width = 12
        guide.column_dimensions["C"].width = 92
        guide.freeze_panes = "A2"

        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)

        response = HttpResponse(
            buf.getvalue(),
            content_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
        )
        response["Content-Disposition"] = (
            'attachment; filename="product_import_template.xlsx"'
        )
        return response


class ImportJobListView(APIView):

    def get(self, request):
        jobs = ImportJob.objects.all()[:50]
        serializer = ImportJobListSerializer(jobs, many=True)
        return Response(serializer.data)


class ImportJobDetailView(APIView):

    def get(self, request, pk):
        try:
            job = ImportJob.objects.get(pk=pk)
        except ImportJob.DoesNotExist:
            return Response(
                {"message": "Import job not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = ImportJobDetailSerializer(job)
        return Response(serializer.data)
