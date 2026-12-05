import io
import tempfile
import zipfile
from unittest.mock import patch

import pymupdf
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APITestCase

from accounts.models import Profile
from brands.models import Brand
from .imports.photo_inbox import (
    accept_suggestions,
    assign_assets,
    import_brochure,
    import_manual_files,
    import_zip,
    unassign_asset,
)
from .models.photo_inbox import PhotoAsset
from .models.product import Product


def make_png(color=(220, 40, 40), size=(500, 500)) -> bytes:
    image = Image.new("RGB", size, color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def make_zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def make_brochure() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "TAPARIA DRILL BIT 20234")
    page.insert_image(pymupdf.Rect(100, 130, 420, 450), stream=make_png())
    data = document.tobytes()
    document.close()
    return data


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class PhotoInboxEngineTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Taparia")
        self.product = Product.objects.create(
            name="TAPARIA DRILL BIT 20234",
            brand=self.brand,
            supplier_code="20234",
            stock=3,
        )

    def test_manual_upload_suggests_from_filename_without_renaming(self):
        upload = SimpleUploadedFile("IMG_20234_front.png", make_png())
        result = import_manual_files([upload])
        self.assertEqual(result["created"], 1)

        asset = PhotoAsset.objects.get()
        self.assertEqual(asset.status, PhotoAsset.Status.SUGGESTED)
        self.assertEqual(asset.suggested_products[0]["id"], self.product.pk)
        self.assertIn("item code", asset.suggested_products[0]["reason"])

    def test_zip_upload_matches_nested_folder_and_name(self):
        data = make_zip(
            {
                "taparia/20234-2.png": make_png(),
                "taparia/20234/IMG_1.png": make_png(),
                "random/photo.png": make_png(size=(420, 420)),
            }
        )
        result = import_zip(data, "photos.zip")
        self.assertEqual(result["created"], 3)

        matched = PhotoAsset.objects.get(original_name="taparia/20234-2.png")
        self.assertEqual(matched.status, PhotoAsset.Status.SUGGESTED)
        self.assertEqual(matched.suggested_products[0]["id"], self.product.pk)

        folder_matched = PhotoAsset.objects.get(original_name="taparia/20234/IMG_1.png")
        self.assertEqual(folder_matched.suggested_products[0]["id"], self.product.pk)

        unmatched = PhotoAsset.objects.get(original_name="random/photo.png")
        self.assertEqual(unmatched.status, PhotoAsset.Status.UNASSIGNED)

    def test_assign_moves_photo_to_product_and_unassign_removes_it(self):
        upload = SimpleUploadedFile("20234.png", make_png())
        import_manual_files([upload])
        asset = PhotoAsset.objects.get()

        with patch("product.tasks.process_product_image.queue_image_processing"):
            assigned = assign_assets([asset], self.product)
        self.assertEqual(assigned, 1)
        asset.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(asset.status, PhotoAsset.Status.ASSIGNED)
        self.assertEqual(asset.assigned_product_id, self.product.pk)
        self.assertEqual(self.product.images.count(), 1)
        self.assertIsNotNone(self.product.thumbnail_id)

        unassign_asset(asset)
        self.product.refresh_from_db()
        self.assertEqual(self.product.images.count(), 0)
        self.assertIsNone(self.product.thumbnail_id)

    def test_accept_suggestions_only_accepts_confident_matches(self):
        import_manual_files([SimpleUploadedFile("20234.png", make_png())])
        import_manual_files([SimpleUploadedFile("nothing.png", make_png())])
        assets = PhotoAsset.objects.filter(status=PhotoAsset.Status.SUGGESTED)

        with patch("product.tasks.process_product_image.queue_image_processing"):
            result = accept_suggestions(assets, min_score=0.9)
        self.assertEqual(result["assigned"], 1)
        self.assertEqual(
            PhotoAsset.objects.filter(status=PhotoAsset.Status.ASSIGNED).count(), 1
        )

    def test_brochure_extracts_page_and_product_image_with_suggestions(self):
        result = import_brochure(make_brochure(), "taparia-2026.pdf")
        self.assertGreaterEqual(result["pages"], 1)
        self.assertGreaterEqual(result["images"], 1)

        images = PhotoAsset.objects.filter(
            source=PhotoAsset.Source.BROCHURE,
            kind=PhotoAsset.Kind.IMAGE,
        )
        self.assertTrue(images.exists())
        first = images.first()
        self.assertEqual(first.page_number, 1)
        self.assertIn("TAPARIA", first.page_text)
        self.assertEqual(first.suggested_products[0]["id"], self.product.pk)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class PhotoInboxApiTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.admin = user_model.objects.create_user(
            username="photo-admin",
            email="photo@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.filter(user=self.admin).update(role=Profile.Role.ADMIN)
        self.viewer = user_model.objects.create_user(
            username="photo-viewer",
            email="photo-viewer@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.filter(user=self.viewer).update(role=Profile.Role.VIEWER)

        self.brand = Brand.objects.create(name="Taparia")
        self.product = Product.objects.create(
            name="TAPARIA DRILL BIT 20234",
            brand=self.brand,
            supplier_code="20234",
            stock=3,
        )

    def test_viewer_cannot_upload(self):
        self.client.force_authenticate(self.viewer)
        response = self.client.post(
            "/product/photo-inbox/upload/",
            {"files": SimpleUploadedFile("20234.png", make_png())},
            format="multipart",
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_uploads_lists_and_assigns(self):
        self.client.force_authenticate(self.admin)
        data = make_zip({"20234.png": make_png()})
        response = self.client.post(
            "/product/photo-inbox/upload/",
            {"file": SimpleUploadedFile("photos.zip", data)},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["summary"]["suggested"], 1)

        listing = self.client.get("/product/photo-inbox/?status=inbox")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["count"], 1)
        asset_id = listing.data["results"][0]["id"]

        with patch("product.tasks.process_product_image.queue_image_processing"):
            assigned = self.client.post(
                "/product/photo-inbox/assign/",
                {"asset_ids": [asset_id], "product_id": self.product.pk},
                format="json",
            )
        self.assertEqual(assigned.status_code, 200)
        self.assertEqual(assigned.data["assigned"], 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.images.count(), 1)

    def test_product_search_finds_by_code(self):
        self.client.force_authenticate(self.admin)
        response = self.client.get("/product/photo-inbox/products/?q=20234")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["id"], self.product.pk)

    def test_brochure_endpoint(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post(
            "/product/photo-inbox/brochures/",
            {"file": SimpleUploadedFile("brochure.pdf", make_brochure())},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201)
        self.assertGreaterEqual(response.data["result"]["pages"], 1)
        self.assertGreaterEqual(response.data["result"]["images"], 1)
