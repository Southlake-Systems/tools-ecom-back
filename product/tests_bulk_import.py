import io
import tempfile
import zipfile
from unittest.mock import patch

import pandas as pd
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from openpyxl import Workbook
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from brands.models import Brand
from .excel.import_engine import ImportFileError, parse_file, run_import
from .excel.import_images import attach_images_to_job
from .models.category import Category
from .models.import_job import ImportJob
from .models.product import Product, ProductImage

User = get_user_model()

TINY_GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04"
    b"\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D"
    b"\x01\x00;"
)


def build_workbook(headers, rows) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def build_zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


class BulkImportParsingTests(TestCase):
    def test_headers_are_case_insensitive(self):
        data = build_workbook(
            ["Name", "Brand", "MRP", "Category"],
            [["Drill", "Bosch", 1000, "Power Tools"]],
        )
        df = parse_file(io.BytesIO(data), "products.xlsx")

        self.assertIn("name", df.columns)
        self.assertIn("brand", df.columns)
        self.assertIn("mrp", df.columns)
        self.assertEqual(df.iloc[0]["name"], "Drill")

    def test_missing_required_column_is_a_clear_error(self):
        data = build_workbook(["name", "price"], [["Drill", 100]])

        with self.assertRaises(ImportFileError) as raised:
            parse_file(io.BytesIO(data), "products.xlsx")

        self.assertIn("brand", str(raised.exception))

    def test_duplicate_headers_are_rejected(self):
        data = build_workbook(
            ["name", "Name", "brand"], [["Drill", "Drill 2", "Bosch"]]
        )

        with self.assertRaises(ImportFileError):
            parse_file(io.BytesIO(data), "products.xlsx")


class BulkImportPriceAndValidationTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")

    def run_rows(self, rows):
        return run_import(pd.DataFrame(rows))

    def test_mrp_only_becomes_the_selling_price(self):
        summary = self.run_rows(
            [{"name": "Drill", "brand": "Bosch", "mrp": 1000}]
        )

        self.assertEqual(summary["created"], 1)
        product = Product.objects.get(name="Drill")
        self.assertEqual(product.price.mrp, 1000)
        self.assertEqual(product.price.selling_price, 1000)
        self.assertEqual(product.price.discount_rate, 0)

    def test_selling_only_becomes_the_mrp(self):
        self.run_rows(
            [{"name": "Drill", "brand": "Bosch", "selling_price": 800}]
        )

        product = Product.objects.get(name="Drill")
        self.assertEqual(product.price.mrp, 800)
        self.assertEqual(product.price.selling_price, 800)

    def test_discount_is_derived_from_mrp_and_selling(self):
        self.run_rows(
            [{"name": "Drill", "brand": "Bosch", "mrp": 2000, "selling_price": 1500}]
        )

        product = Product.objects.get(name="Drill")
        self.assertEqual(product.price.discount_rate, 25)

    def test_selling_price_is_derived_from_discount(self):
        self.run_rows(
            [{"name": "Drill", "brand": "Bosch", "mrp": 2000, "discount_rate": 10}]
        )

        product = Product.objects.get(name="Drill")
        self.assertEqual(product.price.selling_price, 1800)

    def test_negative_stock_is_a_row_error_not_a_crash(self):
        summary = self.run_rows(
            [
                {"name": "Bad", "brand": "Bosch", "stock": -5},
                {"name": "Good", "brand": "Bosch", "stock": 4},
            ]
        )

        self.assertEqual(summary["created"], 1)
        self.assertEqual(summary["failed"], 1)
        self.assertIn("cannot be negative", summary["errors"][0]["error"])
        self.assertFalse(Product.objects.filter(name="Bad").exists())

    def test_failed_row_does_not_poison_the_brand_cache(self):
        summary = self.run_rows(
            [
                {"name": "Bad", "brand": "Makita", "stock": -1},
                {"name": "Good", "brand": "Makita", "stock": 3},
            ]
        )

        self.assertEqual(summary["created"], 1)
        self.assertEqual(summary["failed"], 1)
        self.assertTrue(Product.objects.filter(name="Good").exists())

    def test_non_numeric_stock_is_a_clear_row_error(self):
        summary = self.run_rows(
            [{"name": "Drill", "brand": "Bosch", "stock": "many"}]
        )

        self.assertEqual(summary["failed"], 1)
        self.assertIn("must be a number", summary["errors"][0]["error"])

    def test_new_brands_are_reported_in_the_summary(self):
        existing = Brand.objects.create(name="Makita")
        summary = self.run_rows(
            [
                {"name": "Drill", "brand": "Makita"},
                {"name": "Saw", "brand": "Makteka"},
            ]
        )

        self.assertEqual(summary["new_brands"], ["Makteka"])
        self.assertNotIn(existing.name, summary["new_brands"])

    def test_preview_reports_new_brands_without_creating_them(self):
        summary = run_import(
            pd.DataFrame([{"name": "Saw", "brand": "Makteka"}]), dry_run=True
        )

        self.assertEqual(summary["new_brands"], ["Makteka"])
        self.assertFalse(Brand.objects.filter(name="Makteka").exists())

    def test_missing_brand_is_rejected(self):
        summary = self.run_rows([{"name": "Drill", "brand": None}])
        self.assertEqual(summary["failed"], 1)
        self.assertIn("Brand is required", summary["errors"][0]["error"])

    def test_prices_with_commas_and_currency_are_accepted(self):
        self.run_rows(
            [{"name": "Drill", "brand": "Bosch", "mrp": "₹1,299.00"}]
        )

        self.assertEqual(Product.objects.get(name="Drill").price.mrp, 1299)


class BulkImportCategoryTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")

    def test_multiple_categories_are_split(self):
        run_import(
            pd.DataFrame(
                [
                    {
                        "name": "Drill",
                        "brand": "Bosch",
                        "category": "Power Tools, Drills | Cordless",
                    }
                ]
            )
        )

        product = Product.objects.get(name="Drill")
        self.assertEqual(
            set(product.categories.values_list("name", flat=True)),
            {"Power Tools", "Drills", "Cordless"},
        )

    def test_sku_matching_is_case_insensitive(self):
        Product.objects.create(
            name="Angle Grinder", brand=self.brand, sku="MKT-1", stock=1
        )
        summary = run_import(
            pd.DataFrame(
                [
                    {
                        "name": "Angle Grinder 850W",
                        "brand": "Bosch",
                        "sku": "mkt-1",
                        "stock": 7,
                    }
                ]
            )
        )

        self.assertEqual(summary["updated"], 1)
        self.assertEqual(summary["created"], 0)
        self.assertEqual(Product.objects.count(), 1)

    def test_reimport_replaces_categories(self):
        run_import(
            pd.DataFrame([{"name": "Drill", "brand": "Bosch", "category": "Drills"}])
        )
        run_import(
            pd.DataFrame([{"name": "Drill", "brand": "Bosch", "category": "Saws"}])
        )

        product = Product.objects.get(name="Drill")
        self.assertEqual(list(product.categories.values_list("name", flat=True)), ["Saws"])


class BulkImportApiTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="bulk-admin",
            email="bulk@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.filter(user=self.admin).update(role=Profile.Role.ADMIN)
        self.client.force_authenticate(self.admin)
        self.media = tempfile.mkdtemp()
        self.spreadsheet = build_workbook(
            ["name", "brand", "mrp"], [["Drill", "Bosch", 1000]]
        )

    def upload(self, dry_run=True, with_images=False):
        files = {
            "file": SimpleUploadedFile(
                "products.xlsx",
                self.spreadsheet,
                content_type=(
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                ),
            )
        }
        if dry_run:
            files["dry_run"] = "true"
        if with_images:
            files["images"] = SimpleUploadedFile(
                "photos.zip",
                build_zip({"DRL-1.jpg": TINY_GIF}),
                content_type="application/zip",
            )

        with patch("product.api.import_job_views.run_import_job.delay"):
            return self.client.post("/product/bulk-upload/v2/", files, format="multipart")

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_upload_stores_file_and_photo_zip(self):
        response = self.upload(dry_run=True, with_images=True)

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        job = ImportJob.objects.get(pk=response.data["job_id"])
        self.assertTrue(job.dry_run)
        self.assertTrue(job.image_zip)
        self.assertTrue(response.data["preview"])

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_photo_zip_must_be_a_zip(self):
        files = {
            "file": SimpleUploadedFile("products.xlsx", self.spreadsheet),
            "images": SimpleUploadedFile("photos.txt", b"nope"),
        }
        with patch("product.api.import_job_views.run_import_job.delay"):
            response = self.client.post(
                "/product/bulk-upload/v2/", files, format="multipart"
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_commit_preview_creates_a_live_job(self):
        preview = self.upload(dry_run=True)
        source = ImportJob.objects.get(pk=preview.data["job_id"])
        source.status = ImportJob.Status.DONE
        source.total_rows = 1
        source.created_count = 1
        source.save(update_fields=["status", "total_rows", "created_count"])

        with patch("product.api.import_job_views.run_import_job.delay") as delayed:
            response = self.client.post(
                f"/product/import-jobs/{source.pk}/commit/", format="json"
            )

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertTrue(delayed.called)
        new_job = ImportJob.objects.get(pk=response.data["job_id"])
        self.assertFalse(new_job.dry_run)
        self.assertEqual(new_job.original_name, source.original_name)
        self.assertTrue(new_job.file)
        self.assertEqual(new_job.status, ImportJob.Status.PENDING)
        source.refresh_from_db()
        self.assertEqual(source.committed_job_id, new_job.pk)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_committing_twice_returns_the_same_import(self):
        preview = self.upload(dry_run=True)
        source = ImportJob.objects.get(pk=preview.data["job_id"])
        source.status = ImportJob.Status.DONE
        source.total_rows = 1
        source.created_count = 1
        source.save(update_fields=["status", "total_rows", "created_count"])

        with patch("product.api.import_job_views.run_import_job.delay"):
            first = self.client.post(
                f"/product/import-jobs/{source.pk}/commit/", format="json"
            )
            second = self.client.post(
                f"/product/import-jobs/{source.pk}/commit/", format="json"
            )

        self.assertEqual(first.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(second.data["job_id"], first.data["job_id"])
        self.assertTrue(second.data["already_committed"])

    def test_cannot_commit_a_live_job(self):
        preview = self.upload(dry_run=False)
        source = ImportJob.objects.get(pk=preview.data["job_id"])
        source.status = ImportJob.Status.DONE
        source.save(update_fields=["status"])

        response = self.client.post(
            f"/product/import-jobs/{source.pk}/commit/", format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cannot_commit_unfinished_preview(self):
        preview = self.upload(dry_run=True)
        response = self.client.post(
            f"/product/import-jobs/{preview.data['job_id']}/commit/", format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_template_download_has_instructions_sheet(self):
        response = self.client.get("/product/bulk-upload/template/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        from openpyxl import load_workbook

        workbook = load_workbook(io.BytesIO(response.content))
        self.assertIn("Products", workbook.sheetnames)
        self.assertIn("How to fill this in", workbook.sheetnames)


class BulkImportImageTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")
        self.product = Product.objects.create(
            name="Impact Drill 13mm",
            brand=self.brand,
            sku="DRL-1",
            stock=3,
        )

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    @patch("product.tasks.process_product_image.queue_image_processing")
    def test_images_are_matched_by_sku(self, _queue):
        job = ImportJob.objects.create(
            file=SimpleUploadedFile("products.xlsx", b"placeholder"),
            image_zip=SimpleUploadedFile(
                "photos.zip", build_zip({"DRL-1.jpg": TINY_GIF})
            ),
            original_name="products.xlsx",
        )
        job.results = [{"row": 2, "product_id": self.product.id}]
        job.save(update_fields=["results"])

        stats = attach_images_to_job(job)

        self.assertEqual(stats["images_total"], 1)
        self.assertEqual(stats["images_matched"], 1)
        self.assertEqual(stats["images_attached"], 1)
        image = ProductImage.objects.get(product=self.product)
        self.assertTrue(image.is_primary)
        self.product.refresh_from_db()
        self.assertEqual(self.product.thumbnail_id, image.id)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    @patch("product.tasks.process_product_image.queue_image_processing")
    def test_images_are_matched_by_product_name(self, _queue):
        job = ImportJob.objects.create(
            file=SimpleUploadedFile("products.xlsx", b"placeholder"),
            image_zip=SimpleUploadedFile(
                "photos.zip",
                build_zip({"impact drill 13mm.jpg": TINY_GIF}),
            ),
            original_name="products.xlsx",
        )
        job.results = [{"row": 2, "product_id": self.product.id}]
        job.save(update_fields=["results"])

        stats = attach_images_to_job(job)

        self.assertEqual(stats["images_attached"], 1)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    @patch("product.tasks.process_product_image.queue_image_processing")
    def test_existing_photos_are_not_duplicated(self, _queue):
        ProductImage.objects.create(product=self.product, original=SimpleUploadedFile("x.jpg", TINY_GIF))
        job = ImportJob.objects.create(
            file=SimpleUploadedFile("products.xlsx", b"placeholder"),
            image_zip=SimpleUploadedFile(
                "photos.zip", build_zip({"DRL-1.jpg": TINY_GIF})
            ),
            original_name="products.xlsx",
        )
        job.results = [{"row": 2, "product_id": self.product.id}]
        job.save(update_fields=["results"])

        stats = attach_images_to_job(job)

        self.assertEqual(stats["images_attached"], 0)
        self.assertEqual(ProductImage.objects.filter(product=self.product).count(), 1)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class BulkImportTaskTests(TestCase):
    def setUp(self):
        self.spreadsheet = build_workbook(
            ["name", "brand", "sku", "mrp"],
            [["Angle Grinder", "Makita", "MKT-1", 2500]],
        )

    def make_job(self, dry_run=False, with_images=True):
        files = {
            "file": SimpleUploadedFile("products.xlsx", self.spreadsheet),
            "original_name": "products.xlsx",
            "dry_run": dry_run,
        }
        if with_images:
            files["image_zip"] = SimpleUploadedFile(
                "photos.zip", build_zip({"MKT-1.jpg": TINY_GIF})
            )
        return ImportJob.objects.create(**files)

    @patch("product.tasks.process_product_image.queue_image_processing")
    def test_task_imports_products_and_attaches_photos(self, _queue):
        from .tasks.run_import_job import run_import_job

        job = self.make_job(dry_run=False)
        run_import_job.apply(args=[job.id])

        job.refresh_from_db()
        self.assertEqual(job.status, ImportJob.Status.DONE)
        self.assertEqual(job.created_count, 1)
        self.assertEqual(job.failed_count, 0)
        self.assertEqual(job.images_total, 1)
        self.assertEqual(job.images_attached, 1)
        product = Product.objects.get(sku="MKT-1")
        self.assertTrue(product.images.exists())
        self.assertEqual(product.price.selling_price, 2500)

    @patch("product.tasks.process_product_image.queue_image_processing")
    def test_preview_task_writes_nothing_and_warns_about_photos(self, _queue):
        from .tasks.run_import_job import run_import_job

        job = self.make_job(dry_run=True)
        run_import_job.apply(args=[job.id])

        job.refresh_from_db()
        self.assertEqual(job.status, ImportJob.Status.DONE)
        self.assertEqual(job.created_count, 1)
        self.assertFalse(Product.objects.exists())
        self.assertTrue(
            any("confirm" in warning.lower() for warning in job.warnings)
        )

    def test_bad_headers_fail_without_retrying(self):
        from .tasks.run_import_job import run_import_job

        bad = build_workbook(["name"], [["No brand"]])
        job = ImportJob.objects.create(
            file=SimpleUploadedFile("bad.xlsx", bad),
            original_name="bad.xlsx",
        )
        run_import_job.apply(args=[job.id])

        job.refresh_from_db()
        self.assertEqual(job.status, ImportJob.Status.FAILED)
        self.assertIn("brand", job.errors[0]["error"].lower())
