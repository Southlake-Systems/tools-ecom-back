from collections import Counter

from django.db.models import Q
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminOrPanelReadOnly
from brands.models import Brand
from ..imports.brands import is_review_candidate, save_alias
from ..imports.images import match_images
from ..imports.supplier_stock import assign_brand, stage_job
from ..models.catalog_import import CatalogImportJob, CatalogImportRow
from ..serializers.catalog_import_serializer import (
    CatalogImportJobListSerializer,
    CatalogImportJobSerializer,
    CatalogImportRowSerializer,
)
from ..tasks.catalog_import import commit_catalog_import


MAX_REPORT_BYTES = 100 * 1024 * 1024
MAX_IMAGE_ZIP_BYTES = 1024 * 1024 * 1024
ALLOWED_REPORT_EXTENSIONS = (".xlsx", ".xlsm", ".csv", ".xls")


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"success": False, "message": message}, status=code)


def _refresh_brand_review(job: CatalogImportJob) -> None:
    rows = list(
        job.rows.values_list("brand_name", "brand_candidate", "item_name")
    )
    brand_counter = Counter((brand_name or "Unbranded") for brand_name, _, _ in rows)
    job.brand_summary = [
        {"brand": name, "count": count}
        for name, count in brand_counter.most_common()
    ]

    unmatched_counter: Counter = Counter()
    samples: dict[str, list[str]] = {}
    for brand_name, candidate, item_name in rows:
        if brand_name:
            continue
        key = candidate or "UNKNOWN"
        if not is_review_candidate(key):
            continue
        unmatched_counter[key] += 1
        samples.setdefault(key, [])
        if len(samples[key]) < 3:
            samples[key].append(item_name)

    job.unmatched_brands = [
        {"candidate": name, "count": count, "samples": samples.get(name, [])}
        for name, count in unmatched_counter.most_common(50)
    ]
    job.branded_count = sum(1 for brand_name, _, _ in rows if brand_name)
    job.unbranded_count = sum(1 for brand_name, _, _ in rows if not brand_name)
    job.save(
        update_fields=[
            "brand_summary",
            "unmatched_brands",
            "branded_count",
            "unbranded_count",
        ]
    )


def _queue_commit(job: CatalogImportJob) -> str:
    """Queue the commit task, falling back to a synchronous run in dev."""
    try:
        commit_catalog_import.delay(job.pk)
        return "queued"
    except Exception:
        try:
            commit_catalog_import.run(job.pk)
            return "synchronous"
        except Exception:
            # run_commit already marked the job failed.
            return "synchronous_failed"


class CatalogImportListView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):
        jobs = CatalogImportJob.objects.all()[:50]
        return Response(CatalogImportJobListSerializer(jobs, many=True).data)

    def post(self, request):
        report = request.FILES.get("file")
        if not report:
            return _error("A stock report (.xlsx or .csv) is required.")

        if not any(
            report.name.lower().endswith(ext) for ext in ALLOWED_REPORT_EXTENSIONS
        ):
            return _error("Upload an .xlsx or .csv stock report.")

        if report.name.lower().endswith(".xls"):
            return _error(
                "Old .xls files are not supported. Re-save the report as .xlsx or .csv."
            )

        if report.size > MAX_REPORT_BYTES:
            return _error("The report is larger than the 100 MB limit.")

        job = CatalogImportJob.objects.create(
            file=report,
            original_name=report.name,
            source=CatalogImportJob.Source.SUPPLIER_STOCK,
            created_by=request.user if request.user.is_authenticated else None,
        )

        try:
            stage_job(job)
        except Exception as exc:
            job.refresh_from_db()
            return _error(f"Could not parse the report: {exc}")

        images = request.FILES.get("images")
        image_message = None
        if images:
            image_message = self._store_images(job, images)

        job.refresh_from_db()
        return Response(
            {
                "success": True,
                "job": CatalogImportJobSerializer(job).data,
                "image_message": image_message,
            },
            status=status.HTTP_201_CREATED,
        )

    @staticmethod
    def _store_images(job, images):
        if images.size > MAX_IMAGE_ZIP_BYTES:
            return "Image ZIP ignored: larger than the 1 GB limit."
        if not images.name.lower().endswith(".zip"):
            return "Image upload ignored: expected a .zip file."
        job.image_zip = images
        job.save(update_fields=["image_zip"])
        try:
            match_images(job)
            return "Images matched."
        except Exception as exc:
            return f"Images uploaded but could not be matched: {exc}"


class CatalogImportDetailView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def get(self, request, pk):
        job = CatalogImportJob.objects.filter(pk=pk).first()
        if not job:
            return _error("Import job not found", status.HTTP_404_NOT_FOUND)
        return Response(CatalogImportJobSerializer(job).data)


class CatalogImportRowsView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def get(self, request, pk):
        job = CatalogImportJob.objects.filter(pk=pk).first()
        if not job:
            return _error("Import job not found", status.HTTP_404_NOT_FOUND)

        rows = job.rows.all()
        row_status = request.query_params.get("status")
        if row_status:
            rows = rows.filter(status=row_status)

        if request.query_params.get("unbranded") in ("1", "true", "yes"):
            rows = rows.filter(brand__isnull=True)

        search = request.query_params.get("search", "").strip()
        if search:
            rows = rows.filter(
                Q(item_name__icontains=search)
                | Q(item_code__icontains=search)
                | Q(brand_candidate__icontains=search)
            )

        try:
            page = max(int(request.query_params.get("page", 1)), 1)
            page_size = int(request.query_params.get("page_size", 50))
        except (TypeError, ValueError):
            page, page_size = 1, 50
        page_size = min(max(page_size, 1), 200)

        count = rows.count()
        offset = (page - 1) * page_size
        page_rows = rows.select_related("brand")[offset : offset + page_size]
        return Response(
            {
                "count": count,
                "page": page,
                "page_size": page_size,
                "results": CatalogImportRowSerializer(page_rows, many=True).data,
            }
        )


class CatalogImportRowDetailView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def patch(self, request, pk, row_id):
        job = CatalogImportJob.objects.filter(pk=pk).first()
        if not job:
            return _error("Import job not found", status.HTTP_404_NOT_FOUND)
        row = job.rows.filter(pk=row_id).first()
        if not row:
            return _error("Import row not found", status.HTTP_404_NOT_FOUND)

        if "brand_id" in request.data:
            brand_id = request.data.get("brand_id")
            if brand_id in (None, "", 0):
                row.brand = None
                row.brand_name = ""
                row.brand_source = ""
                row.brand_confidence = 0
            else:
                brand = Brand.objects.filter(pk=brand_id).first()
                if not brand:
                    return _error("Brand not found")
                row.brand = brand
                row.brand_name = brand.name
                row.brand_source = "manual"
                row.brand_confidence = 1

        if "item_name" in request.data:
            name = str(request.data.get("item_name") or "").strip()
            if not name:
                return _error("Item name cannot be blank.")
            row.item_name = name

        if "rate" in request.data:
            from ..imports.supplier_stock import parse_decimal

            row.rate = parse_decimal(request.data.get("rate"))

        if row.brand is None:
            row.status = CatalogImportRow.Status.UNBRANDED
        elif row.rate is None or row.rate <= 0:
            row.status = CatalogImportRow.Status.NO_PRICE
        else:
            row.status = CatalogImportRow.Status.READY

        row.save()
        _refresh_brand_review(job)
        return Response(CatalogImportRowSerializer(row).data)


class CatalogImportMapBrandView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def post(self, request, pk):
        job = CatalogImportJob.objects.filter(pk=pk).first()
        if not job:
            return _error("Import job not found", status.HTTP_404_NOT_FOUND)

        candidate = str(request.data.get("candidate") or "").strip()
        if not candidate:
            return _error("A candidate prefix is required.")

        brand = None
        brand_id = request.data.get("brand_id")
        if brand_id not in (None, "", 0):
            brand = Brand.objects.filter(pk=brand_id).first()
            if not brand:
                return _error("Brand not found.")
        else:
            brand_name = str(request.data.get("brand_name") or "").strip()
            if not brand_name:
                return _error("Choose a brand or enter a new brand name.")
            if len(brand_name) > 100:
                return _error("Brand names are limited to 100 characters.")
            brand = Brand.objects.filter(name__iexact=brand_name).first()
            if brand is None:
                brand = Brand.objects.create(name=brand_name)

        updated = assign_brand(job, candidate, brand)

        if str(request.data.get("save_alias", "true")).lower() not in (
            "false",
            "0",
            "no",
        ):
            save_alias(brand, candidate)

        _refresh_brand_review(job)
        job.refresh_from_db()
        return Response(
            {
                "success": True,
                "updated": updated,
                "brand": {"id": brand.id, "name": brand.name},
                "job": CatalogImportJobSerializer(job).data,
            }
        )


class CatalogImportCommitView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def post(self, request, pk):
        job = CatalogImportJob.objects.filter(pk=pk).first()
        if not job:
            return _error("Import job not found", status.HTTP_404_NOT_FOUND)

        if not job.product_count:
            return _error("There are no products to commit.")

        # Atomic claim so two admins cannot start two commits for one job.
        claimed = CatalogImportJob.objects.filter(
            pk=job.pk,
            status__in=(
                CatalogImportJob.Status.PREVIEW,
                CatalogImportJob.Status.FAILED,
            ),
        ).update(status=CatalogImportJob.Status.COMMITTING, errors=[])
        if not claimed:
            job.refresh_from_db()
            return _error(
                f"Job is {job.status}; only preview-ready jobs can be committed."
            )

        job.refresh_from_db()
        mode = _queue_commit(job)
        job.refresh_from_db()
        return Response(
            {
                "success": True,
                "mode": mode,
                "job": CatalogImportJobSerializer(job).data,
            },
            status=status.HTTP_202_ACCEPTED,
        )


class CatalogImportImagesView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, pk):
        job = CatalogImportJob.objects.filter(pk=pk).first()
        if not job:
            return _error("Import job not found", status.HTTP_404_NOT_FOUND)

        images = request.FILES.get("file") or request.FILES.get("images")
        if not images:
            return _error("An image ZIP is required.")
        if not images.name.lower().endswith(".zip"):
            return _error("Upload the photos as a single .zip file.")
        if images.size > MAX_IMAGE_ZIP_BYTES:
            return _error("The image ZIP is larger than the 1 GB limit.")

        job.image_zip = images
        job.save(update_fields=["image_zip"])

        try:
            result = match_images(job)
        except Exception as exc:
            return _error(f"Could not read the image ZIP: {exc}")

        job.refresh_from_db()
        return Response(
            {
                "success": True,
                "images": result,
                "job": CatalogImportJobSerializer(job).data,
            }
        )
