import io
import tempfile
import zipfile
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from openpyxl import Workbook
from rest_framework.test import APITestCase

from accounts.models import Profile
from brands.models import Brand
from .imports.brands import BrandMatcher
from .imports.commit import run_commit
from .imports.images import match_images
from .imports.supplier_stock import parse_stock_report, stage_job
from .models.catalog_import import CatalogImportJob
from .models.product import Product


def build_report() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["YES ARE POWER TOOLS 2026-2027"])
    sheet.append(["Stock Report"])
    sheet.append(["Report Period : 29-Nov-2026"])
    sheet.append(["No", "Item Code", "Item Name", "Quantity", "SRate", ""])
    sheet.append([1, "------", "------", 1, 0, None])
    sheet.append([2, "20234", "TAPARIA DRILL BIT 20234", 2, 100, None])
    sheet.append([3, " 20234 ", "TAPARIA DRILL BIT 20234", 3, 120, None])
    sheet.append([4, "2214752", "ARMATURE HINGE 2214752", 1, 0, None])
    sheet.append([5, "", "GENERATOR 3 KV", 1, 500, None])
    sheet.append([6, "", "GENERATOR 3 KV", 2, 500, None])
    sheet.append([7, "ABC1", "KENYU GRINDER ABC1", -2, 450, None])
    sheet.append([None, None, None, None, None, None])
    sheet.append(["Created 29-Nov-2026 , Generated : admin"])

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class SupplierStockParserTests(TestCase):
    def setUp(self):
        self.data = build_report()

    def test_header_skips_metadata_and_footer(self):
        rows, meta = parse_stock_report(io.BytesIO(self.data), "stock.xlsx")
        self.assertEqual(meta["header_row"], 4)
        self.assertEqual(meta["product_count"], 4)
        self.assertEqual(meta["duplicate_rows"], 2)
        self.assertEqual(len(rows), 4)

    def test_duplicate_codes_are_merged_and_quantities_summed(self):
        rows, _meta = parse_stock_report(io.BytesIO(self.data), "stock.xlsx")
        drill = next(row for row in rows if row.item_code == "20234")
        self.assertEqual(drill.quantity, Decimal("5"))
        self.assertEqual(drill.source_rows, 2)
        self.assertEqual(drill.rate, Decimal("120"))
        self.assertIn("rate varies", " ".join(drill.issues))

    def test_descriptive_code_falls_back_to_name_grouping(self):
        rows, _meta = parse_stock_report(io.BytesIO(self.data), "stock.xlsx")
        generator = next(row for row in rows if "GENERATOR" in row.item_name)
        self.assertEqual(generator.item_code, "")
        self.assertTrue(generator.group_key.startswith("name:"))
        self.assertEqual(generator.quantity, Decimal("3"))

    def test_csv_reports_are_supported(self):
        csv_data = (
            "Stock Report\n"
            "No,Item Code,Item Name,Quantity,SRate\n"
            "1,20234,TAPARIA DRILL BIT 20234,2,100\n"
            "2,20234,TAPARIA DRILL BIT 20234,3,120\n"
        ).encode()
        rows, meta = parse_stock_report(io.BytesIO(csv_data), "stock.csv")
        self.assertEqual(meta["product_count"], 1)
        self.assertEqual(rows[0].quantity, Decimal("5"))

    def test_brand_is_parsed_and_unknown_rows_are_left_for_review(self):
        rows, _meta = parse_stock_report(io.BytesIO(self.data), "stock.xlsx")
        by_name = {row.item_name: row for row in rows}
        self.assertEqual(by_name["TAPARIA DRILL BIT 20234"].brand_name, "Taparia")
        self.assertEqual(by_name["KENYU GRINDER ABC1"].brand_name, "Kenyu")
        self.assertEqual(by_name["ARMATURE HINGE 2214752"].brand_name, "")
        self.assertTrue(by_name["ARMATURE HINGE 2214752"].brand_candidate)


class BrandMatcherTests(TestCase):
    def test_matches_at_start_and_mid_name(self):
        Brand.objects.create(name="Makita")
        matcher = BrandMatcher()
        brand, _alias, confidence, _source = matcher.match("MAKITA ANGLE GRINDER")
        self.assertEqual(brand.name, "Makita")
        self.assertEqual(confidence, 1.0)

        brand, _alias, confidence, _source = matcher.match(
            "ARMATURE FOR GRINDER KENYU KYP4-1200"
        )
        self.assertEqual(brand.name, "Kenyu")
        self.assertLess(confidence, 1.0)

    def test_does_not_match_inside_a_word(self):
        Brand.objects.create(name="Ace")
        matcher = BrandMatcher()
        brand, _alias, _confidence, _source = matcher.match("SURFACE FACE PLATE")
        self.assertIsNone(brand)

    def test_saved_alias_is_used(self):
        brand = Brand.objects.create(name="Velmoc")
        brand.aliases.create(alias="VM Tools")
        matcher = BrandMatcher()
        match, _alias, _confidence, source = matcher.match("VM TOOLS GRINDER")
        self.assertEqual(match, brand)
        self.assertEqual(source, "alias")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class CatalogImportCommitTests(TestCase):
    def setUp(self):
        self.data = build_report()
        self.job = CatalogImportJob.objects.create(
            file=SimpleUploadedFile(
                "stock.xlsx",
                self.data,
                content_type=(
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                ),
            ),
            original_name="stock.xlsx",
        )
        stage_job(self.job)
        self.job.refresh_from_db()

    def test_staging_builds_reviewable_rows(self):
        self.assertEqual(self.job.status, CatalogImportJob.Status.PREVIEW)
        self.assertEqual(self.job.rows.count(), 4)
        self.assertEqual(self.job.branded_count, 2)
        self.assertEqual(self.job.unbranded_count, 2)
        self.assertEqual(self.job.missing_price_count, 1)
        self.assertEqual(self.job.rows.filter(quantity__lt=0).count(), 1)

    def test_commit_creates_products_and_is_idempotent(self):
        run_commit(self.job)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, CatalogImportJob.Status.DONE)
        self.assertEqual(Product.objects.count(), 4)

        drill = Product.objects.get(supplier_code="20234")
        self.assertEqual(drill.stock, 5)
        self.assertEqual(drill.price.selling_price, Decimal("120.00"))
        self.assertEqual(drill.brand.name, "Taparia")
        self.assertTrue(drill.is_active)

        zero_price = Product.objects.get(supplier_code="2214752")
        self.assertFalse(zero_price.is_active)
        self.assertEqual(zero_price.brand.name, "Generic")

        negative = Product.objects.get(supplier_code="ABC1")
        self.assertEqual(negative.stock, 0)

        run_commit(self.job)
        self.job.refresh_from_db()
        self.assertEqual(Product.objects.count(), 4)
        self.assertEqual(self.job.created_count, 0)
        self.assertEqual(self.job.updated_count, 4)

    def test_images_are_matched_and_attached(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            zf.writestr("20234.jpg", b"not-a-real-jpeg")
            zf.writestr("photos/2214752.png", b"still-not-a-jpeg")
            zf.writestr("photos/KENYU GRINDER ABC1.jpg", b"definitely-not-a-jpeg")
        buffer.seek(0)

        self.job.image_zip = File(buffer, name="photos.zip")
        self.job.save(update_fields=["image_zip"])

        result = match_images(self.job)
        self.assertEqual(result["images_total"], 3)
        self.assertEqual(result["image_rows_matched"], 3)
        self.assertEqual(
            self.job.rows.get(item_code="20234").image_names, ["20234.jpg"]
        )

        # Skip the real Pillow resize; these are not valid JPEGs.
        with patch(
            "product.tasks.process_product_image.queue_image_processing"
        ):
            run_commit(self.job)
        self.job.refresh_from_db()
        self.assertEqual(Product.objects.count(), 4)
        self.assertEqual(
            Product.objects.get(supplier_code="20234").images.count(), 1
        )
        self.assertTrue(
            Product.objects.get(supplier_code="20234").thumbnail_id is not None
        )


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class CatalogImportApiTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.admin = user_model.objects.create_user(
            username="importer",
            email="importer@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.filter(user=self.admin).update(
            role=Profile.Role.ADMIN
        )
        self.viewer = user_model.objects.create_user(
            username="viewer",
            email="viewer@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.filter(user=self.viewer).update(
            role=Profile.Role.VIEWER
        )
        self.data = build_report()

    def _upload(self):
        self.client.force_authenticate(self.admin)
        file = SimpleUploadedFile(
            "stock.xlsx",
            self.data,
            content_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
        )
        return self.client.post(
            "/product/catalog-imports/", {"file": file}, format="multipart"
        )

    def test_viewer_cannot_stage_a_report(self):
        self.client.force_authenticate(self.viewer)
        file = SimpleUploadedFile("stock.xlsx", self.data)
        response = self.client.post(
            "/product/catalog-imports/", {"file": file}, format="multipart"
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_can_stage_review_and_map_brand(self):
        response = self._upload()
        self.assertEqual(response.status_code, 201)
        job = response.data["job"]
        self.assertEqual(job["status"], "preview_ready")
        self.assertEqual(job["product_count"], 4)

        rows = self.client.get(
            f"/product/catalog-imports/{job['id']}/rows/?unbranded=true"
        )
        self.assertEqual(rows.status_code, 200)
        self.assertEqual(rows.data["count"], 2)

        brand = Brand.objects.create(name="Armature Corp")
        mapped = self.client.post(
            f"/product/catalog-imports/{job['id']}/map-brand/",
            {"candidate": "ARMATURE", "brand_id": brand.id},
            format="json",
        )
        self.assertEqual(mapped.status_code, 200)
        self.assertGreater(mapped.data["updated"], 0)

        detail = self.client.get(f"/product/catalog-imports/{job['id']}/")
        self.assertLess(detail.data["unbranded_count"], 2)
        self.assertTrue(
            Brand.objects.get(pk=brand.id).aliases.filter(alias="ARMATURE").exists()
        )

    def test_commit_endpoint_runs_commit(self):
        response = self._upload()
        job_id = response.data["job"]["id"]
        from product.imports.commit import run_commit
        from product.models.catalog_import import CatalogImportJob

        with patch(
            "product.api.catalog_import_views._queue_commit",
            side_effect=lambda job: run_commit(job) or "synchronous",
        ):
            response = self.client.post(
                f"/product/catalog-imports/{job_id}/commit/"
            )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(Product.objects.count(), 4)
        self.assertEqual(
            CatalogImportJob.objects.get(pk=job_id).status,
            CatalogImportJob.Status.DONE,
        )
