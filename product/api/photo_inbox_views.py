import os

from django.db.models import Count, Q
from django.contrib.postgres.search import TrigramSimilarity
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminOrPanelReadOnly
from ..imports.photo_inbox import (
    assign_assets,
    accept_suggestions,
    import_brochure,
    import_manual_files,
    import_zip,
    resuggest_assets,
    unassign_asset,
)
from ..models.photo_inbox import PhotoAsset
from ..models.product import Product
from ..serializers.photo_inbox_serializer import PhotoAssetSerializer


MAX_IMAGE_BYTES = 30 * 1024 * 1024
MAX_ZIP_BYTES = 1024 * 1024 * 1024
MAX_BROCHURE_BYTES = 200 * 1024 * 1024
MAX_ASSETS_PER_ACTION = 1000
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"success": False, "message": message}, status=code)


def _summary() -> dict:
    counts = {
        row["status"]: row["count"]
        for row in PhotoAsset.objects.values("status").annotate(count=Count("id"))
    }
    sources = {
        row["source"]: row["count"]
        for row in PhotoAsset.objects.values("source").annotate(count=Count("id"))
    }
    total = sum(counts.values())
    return {
        "total": total,
        "unassigned": counts.get(PhotoAsset.Status.UNASSIGNED, 0),
        "suggested": counts.get(PhotoAsset.Status.SUGGESTED, 0),
        "assigned": counts.get(PhotoAsset.Status.ASSIGNED, 0),
        "ignored": counts.get(PhotoAsset.Status.IGNORED, 0),
        "inbox": counts.get(PhotoAsset.Status.UNASSIGNED, 0)
        + counts.get(PhotoAsset.Status.SUGGESTED, 0),
        "sources": sources,
    }


class PhotoInboxListView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def get(self, request):
        assets = PhotoAsset.objects.select_related("assigned_product")

        status_filter = request.query_params.get("status", "").strip()
        if status_filter == "inbox":
            assets = assets.filter(
                status__in=[
                    PhotoAsset.Status.UNASSIGNED,
                    PhotoAsset.Status.SUGGESTED,
                ]
            )
        elif status_filter:
            assets = assets.filter(status=status_filter)

        source = request.query_params.get("source", "").strip()
        if source:
            assets = assets.filter(source=source)

        kind = request.query_params.get("kind", "").strip()
        if kind:
            assets = assets.filter(kind=kind)

        brochure = request.query_params.get("brochure", "").strip()
        if brochure:
            assets = assets.filter(brochure_name__icontains=brochure)

        search = request.query_params.get("search", "").strip()
        if search:
            assets = assets.filter(
                Q(original_name__icontains=search)
                | Q(folder_hint__icontains=search)
                | Q(page_text__icontains=search)
                | Q(assigned_product__name__icontains=search)
                | Q(assigned_product__supplier_code__icontains=search)
            )

        # Brochure pages read best in page order; uploads read newest first.
        if source == PhotoAsset.Source.BROCHURE:
            assets = assets.order_by("brochure_name", "page_number", "kind", "position", "id")
        else:
            assets = assets.order_by("-created_at", "position", "id")

        try:
            page = max(int(request.query_params.get("page", 1)), 1)
            page_size = int(request.query_params.get("page_size", 60))
        except (TypeError, ValueError):
            page, page_size = 1, 60
        page_size = min(max(page_size, 1), 200)

        count = assets.count()
        offset = (page - 1) * page_size
        page_assets = assets[offset : offset + page_size]
        serializer = PhotoAssetSerializer(
            page_assets, many=True, context={"request": request}
        )
        return Response(
            {
                "count": count,
                "page": page,
                "page_size": page_size,
                "summary": _summary(),
                "results": serializer.data,
            }
        )


class PhotoInboxUploadView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        single = request.FILES.get("file")
        files = request.FILES.getlist("files")

        if single and not files:
            files = [single]
        if not files:
            return _error("Select photos or a .zip file.")

        ocr = str(request.data.get("ocr", "")).lower() in (
            "1",
            "true",
            "yes",
            "on",
        )

        archive = next(
            (upload for upload in files if upload.name.lower().endswith(".zip")),
            None,
        )
        if archive is not None:
            if len(files) > 1:
                return _error("Upload either one .zip or individual photos, not both.")
            if archive.size > MAX_ZIP_BYTES:
                return _error("The photo ZIP is larger than the 1 GB limit.")
            try:
                result = import_zip(
                    archive.read(), archive.name, request.user, ocr=ocr
                )
            except Exception as exc:
                return _error(f"Could not read the ZIP: {exc}")
            return Response(
                {"success": True, "result": result, "summary": _summary()},
                status=status.HTTP_201_CREATED,
            )

        for upload in files:
            extension = os.path.splitext(upload.name)[1].lower()
            if extension not in IMAGE_EXTENSIONS:
                return _error(f"{upload.name} is not a supported image.")
            if upload.size > MAX_IMAGE_BYTES:
                return _error(f"{upload.name} is larger than 30 MB.")

        result = import_manual_files(files, request.user, ocr=ocr)
        return Response(
            {"success": True, "result": result, "summary": _summary()},
            status=status.HTTP_201_CREATED,
        )


class PhotoInboxBrochureView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        upload = request.FILES.get("file")
        if not upload:
            return _error("Select a brochure PDF.")
        if not upload.name.lower().endswith(".pdf"):
            return _error("Upload the brochure as a .pdf file.")
        if upload.size > MAX_BROCHURE_BYTES:
            return _error("The brochure is larger than the 200 MB limit.")

        try:
            result = import_brochure(upload.read(), upload.name, request.user)
        except Exception as exc:
            return _error(f"Could not read the brochure: {exc}")

        return Response(
            {"success": True, "result": result, "summary": _summary()},
            status=status.HTTP_201_CREATED,
        )


class PhotoInboxAssignView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def post(self, request):
        asset_ids = request.data.get("asset_ids") or []
        product_id = request.data.get("product_id")
        if not asset_ids:
            return _error("Select at least one photo.")
        if len(asset_ids) > MAX_ASSETS_PER_ACTION:
            return _error("Assign at most 1000 photos at a time.")
        if not product_id:
            return _error("Choose a product.")

        product = Product.objects.filter(pk=product_id).first()
        if product is None:
            return _error("Product not found.", status.HTTP_404_NOT_FOUND)

        assets = list(
            PhotoAsset.objects.filter(pk__in=asset_ids).exclude(
                status=PhotoAsset.Status.IGNORED
            )
        )
        count = assign_assets(assets, product)
        return Response(
            {
                "success": True,
                "assigned": count,
                "product": {"id": product.id, "name": product.name},
                "summary": _summary(),
            }
        )


class PhotoInboxAcceptView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def post(self, request):
        asset_ids = request.data.get("asset_ids") or []
        assets = PhotoAsset.objects.filter(
            status__in=[
                PhotoAsset.Status.UNASSIGNED,
                PhotoAsset.Status.SUGGESTED,
            ]
        )
        if asset_ids:
            if len(asset_ids) > MAX_ASSETS_PER_ACTION:
                return _error("Accept at most 1000 suggestions at a time.")
            assets = assets.filter(pk__in=asset_ids)
        else:
            # "Accept all" only touches extracted product images, not full
            # brochure pages. Keep one click bounded; the rest stay in the
            # inbox and the button can be clicked again.
            assets = assets.filter(
                status=PhotoAsset.Status.SUGGESTED,
                kind=PhotoAsset.Kind.IMAGE,
            )[:500]

        try:
            min_score = float(request.data.get("min_score", 0.9))
        except (TypeError, ValueError):
            min_score = 0.9

        result = accept_suggestions(assets, min_score=min_score)
        return Response(
            {
                "success": True,
                **result,
                "summary": _summary(),
            }
        )


class PhotoInboxResuggestView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def post(self, request):
        asset_ids = request.data.get("asset_ids") or []
        assets = PhotoAsset.objects.exclude(
            status=PhotoAsset.Status.ASSIGNED
        ).exclude(status=PhotoAsset.Status.IGNORED)
        if asset_ids:
            assets = assets.filter(pk__in=asset_ids)
        if not assets.exists():
            return Response(
                {"success": True, "updated": 0, "summary": _summary()}
            )
        updated = resuggest_assets(assets)
        return Response(
            {"success": True, "updated": updated, "summary": _summary()}
        )


class PhotoInboxIgnoreView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def post(self, request):
        asset_ids = request.data.get("asset_ids") or []
        if not asset_ids:
            return _error("Select at least one photo.")
        updated = PhotoAsset.objects.filter(
            pk__in=asset_ids,
            status__in=[
                PhotoAsset.Status.UNASSIGNED,
                PhotoAsset.Status.SUGGESTED,
            ],
        ).update(status=PhotoAsset.Status.IGNORED)
        return Response({"success": True, "updated": updated, "summary": _summary()})


class PhotoInboxUnassignView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def post(self, request):
        asset_id = request.data.get("asset_id")
        asset = PhotoAsset.objects.filter(pk=asset_id).first()
        if asset is None:
            return _error("Photo not found.", status.HTTP_404_NOT_FOUND)
        if asset.status != PhotoAsset.Status.ASSIGNED:
            return _error("This photo is not assigned.")
        unassign_asset(asset)
        return Response({"success": True, "summary": _summary()})


class PhotoInboxDeleteView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def post(self, request):
        asset_ids = request.data.get("asset_ids") or []
        if not asset_ids:
            return _error("Select at least one photo.")
        assets = list(PhotoAsset.objects.filter(pk__in=asset_ids))
        for asset in assets:
            if asset.status == PhotoAsset.Status.ASSIGNED:
                unassign_asset(asset)
            asset.file.delete(save=False)
            if asset.thumbnail:
                asset.thumbnail.delete(save=False)
            asset.delete()
        return Response(
            {"success": True, "deleted": len(assets), "summary": _summary()}
        )


class PhotoInboxProductSearchView(APIView):
    permission_classes = [IsAdminOrPanelReadOnly]

    def get(self, request):
        query = request.query_params.get("q", "").strip()
        if len(query) < 2:
            return Response([])

        products = (
            Product.objects.select_related("brand")
            .annotate(similarity=TrigramSimilarity("name", query))
            .filter(
                Q(name__icontains=query)
                | Q(supplier_code__icontains=query)
                | Q(brand__name__icontains=query)
                | Q(similarity__gt=0.12)
            )
            .order_by("-similarity", "name")[:20]
        )

        return Response(
            [
                {
                    "id": product.id,
                    "name": product.name,
                    "brand": product.brand.name if product.brand_id else "",
                    "code": product.supplier_code,
                }
                for product in products
            ]
        )
