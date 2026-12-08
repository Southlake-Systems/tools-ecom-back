import json
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from brands.models import Brand

from .excel.import_engine import process_row
from .models.category import Category
from .models.product import Product, ProductImage, ProductPrice

User = get_user_model()

# 1x1 transparent GIF, enough for ImageField validation in tests.
TINY_GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04"
    b"\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D"
    b"\x01\x00;"
)


class ProductCommerceFieldsTests(APITestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")
        self.active = Product.objects.create(
            name="Active Drill", brand=self.brand, stock=4
        )
        self.inactive = Product.objects.create(
            name="Retired Drill", brand=self.brand, stock=0, is_active=False
        )

    def test_slug_and_sku_are_generated(self):
        self.assertEqual(self.active.slug, "active-drill")
        self.assertTrue(self.active.sku.startswith("YS-"))

    def test_duplicate_names_get_unique_slugs(self):
        other = Product.objects.create(
            name="Active Drill", brand=self.brand, stock=1
        )
        self.assertNotEqual(other.slug, self.active.slug)

    def test_storefront_list_hides_inactive_products(self):
        response = self.client.get("/product/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        names = [p["name"] for p in response.data["results"]]
        self.assertIn("Active Drill", names)
        self.assertNotIn("Retired Drill", names)

    def test_admin_can_include_inactive_products(self):
        staff = User.objects.create_user(
            username="admin",
            email="admin@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.filter(user=staff).update(role=Profile.Role.ADMIN)

        from accounts.utils import get_role

        self.assertEqual(get_role(staff), Profile.Role.ADMIN)

        self.client.force_authenticate(staff)
        response = self.client.get("/product/?include_inactive=true")
        names = [p["name"] for p in response.data["results"]]
        self.assertIn("Retired Drill", names)

    def test_page_serializer_has_stable_image_contract(self):
        self.client.force_authenticate(None)
        from .serializers.product_page_serializer import ProductPageSerializer

        data = ProductPageSerializer(self.active).data
        self.assertEqual(data["image"], [])
        self.assertIsNone(data["thumbnail"])
        self.assertIn("is_in_stock", data)
        self.assertIn("slug", data)
        self.assertIn("sku", data)


class BulkImportSkuUpsertTests(TestCase):
    """Re-importing a row must update the product that owns the SKU."""

    def setUp(self):
        self.brand = Brand.objects.create(name="iBELL")
        self.product = Product.objects.create(
            name="IBELL OLD NAME",
            brand=self.brand,
            sku="IBLAG1070",
            stock=1,
        )
        ProductPrice.objects.create(
            product=self.product, mrp=100, selling_price=100, discount_rate=0
        )

    def test_row_with_existing_sku_updates_instead_of_failing(self):
        row = {
            "name": "Angle Grinder 850W",
            "brand": "iBELL",
            "sku": "IBLAG1070",
            "stock": 5,
            "selling_price": 250,
            "is_active": "TRUE",
        }
        result = process_row(row, 2, {}, list(row.keys()))

        self.assertEqual(result["status"], "updated")
        self.assertEqual(Product.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.name, "Angle Grinder 850W")
        self.assertEqual(self.product.stock, 5)
        self.assertEqual(self.product.price.selling_price, 250)


class StorefrontDiscoveryTests(APITestCase):
    """Filtering, sorting and category summaries used by the storefront."""

    def setUp(self):
        self.brand = Brand.objects.create(name="Makita")
        self.other_brand = Brand.objects.create(name="Bosch")
        self.category = Category.objects.create(name="Drills", slug="drills")

        self.cheap = Product.objects.create(
            name="Cheap Drill", brand=self.brand, stock=3
        )
        self.cheap.categories.add(self.category)
        ProductPrice.objects.create(
            product=self.cheap, mrp=1000, selling_price=800, discount_rate=20
        )

        self.premium = Product.objects.create(
            name="Premium Drill", brand=self.brand, stock=0
        )
        self.premium.categories.add(self.category)
        ProductPrice.objects.create(
            product=self.premium, mrp=5000, selling_price=5000, discount_rate=0
        )

        self.other = Product.objects.create(
            name="Bosch Grinder", brand=self.other_brand, stock=6
        )
        ProductPrice.objects.create(
            product=self.other, mrp=3000, selling_price=2500, discount_rate=17
        )

    def names(self, query):
        response = self.client.get(f"/product/{query}")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return [row["name"] for row in response.data["results"]]

    def test_filter_by_category_slug(self):
        self.assertEqual(
            set(self.names("?category=drills")), {"Cheap Drill", "Premium Drill"}
        )

    def test_filter_by_brand_slug(self):
        self.assertEqual(
            set(self.names("?brand=makita")), {"Cheap Drill", "Premium Drill"}
        )

    def test_filter_in_stock(self):
        self.assertEqual(
            set(self.names("?in_stock=true")), {"Cheap Drill", "Bosch Grinder"}
        )

    def test_filter_deals(self):
        self.assertEqual(set(self.names("?deals=true")), {"Cheap Drill", "Bosch Grinder"})

    def test_price_range_and_sort(self):
        self.assertEqual(
            set(self.names("?min_price=1000")), {"Premium Drill", "Bosch Grinder"}
        )
        self.assertEqual(self.names("?sort=price_asc")[0], "Cheap Drill")

    def test_product_serializer_exposes_rating_fields(self):
        data = self.client.get("/product/?page_size=1").data["results"][0]
        self.assertIn("rating_average", data)
        self.assertIn("review_count", data)

    def test_category_summary_has_storefront_fields(self):
        response = self.client.get("/product/category/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        drills = next(
            row for row in response.data["response"] if row["slug"] == "drills"
        )
        self.assertEqual(drills["min_price"], 800.0)
        self.assertEqual(drills["product_count"], 2)
        self.assertIn("image", drills)


class RelatedProductsTests(APITestCase):
    """Manual curation plus automatic related-product fallback."""

    def setUp(self):
        from accounts.models import Profile
        from django.contrib.auth import get_user_model
        from .models.product import RelatedProduct

        self.RelatedProduct = RelatedProduct
        self.brand = Brand.objects.create(name="Makita")
        self.other_brand = Brand.objects.create(name="Bosch")
        self.unrelated_brand = Brand.objects.create(name="Generic")

        self.drills = Category.objects.create(name="Drills", slug="drills")
        self.accessories = Category.objects.create(
            name="Accessories", slug="accessories"
        )
        self.other = Category.objects.create(name="Other", slug="other")

        self.current = self.make("Current Drill", self.brand, 1000)
        self.current.categories.add(self.drills)

        self.same_brand = self.make("Makita Bit Set", self.brand, 1100)
        self.same_brand.categories.add(self.accessories)

        self.same_category = self.make("Bosch Drill", self.other_brand, 1050)
        self.same_category.categories.add(self.drills)

        self.unrelated = self.make("Garden Hose", self.unrelated_brand, 1000)
        self.unrelated.categories.add(self.other)

        User = get_user_model()
        self.admin = User.objects.create_user(
            username="related_admin",
            email="related@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.update_or_create(
            user=self.admin, defaults={"role": Profile.Role.ADMIN}
        )

    def make(self, name, brand, price):
        product = Product.objects.create(name=name, brand=brand, stock=5)
        ProductPrice.objects.create(
            product=product,
            mrp=price,
            selling_price=price,
            discount_rate=0,
        )
        return product

    def test_manual_products_come_first_in_saved_order(self):
        self.RelatedProduct.objects.create(
            source=self.current, product=self.unrelated, position=0
        )
        self.RelatedProduct.objects.create(
            source=self.current, product=self.same_brand, position=1
        )

        response = self.client.get(
            f"/product/{self.current.id}/related/?limit=3"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = [row["id"] for row in response.data["results"]]
        self.assertEqual(ids[:2], [self.unrelated.id, self.same_brand.id])
        self.assertEqual(response.data["manual_count"], 2)

    def test_auto_fallback_uses_brand_category_price_not_unrelated(self):
        response = self.client.get(
            f"/product/{self.current.id}/related/?limit=2"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {row["id"] for row in response.data["results"]}

        self.assertIn(self.same_category.id, ids)
        self.assertIn(self.same_brand.id, ids)
        self.assertNotIn(self.unrelated.id, ids)
        self.assertNotIn(self.current.id, ids)

    def test_manual_limit_leaves_room_for_auto(self):
        self.RelatedProduct.objects.create(
            source=self.current, product=self.unrelated, position=0
        )
        response = self.client.get(
            f"/product/{self.current.id}/related/?limit=3"
        )
        ids = [row["id"] for row in response.data["results"]]
        self.assertEqual(ids[0], self.unrelated.id)
        self.assertEqual(len(ids), 3)

    def test_staff_can_set_manual_related_order(self):
        self.client.force_authenticate(self.admin)
        response = self.client.put(
            f"/product/{self.current.id}/related/manage/",
            {"product_ids": [self.same_brand.id, self.same_category.id]},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["manual_ids"],
            [self.same_brand.id, self.same_category.id],
        )

    def test_cannot_relate_product_to_itself(self):
        self.client.force_authenticate(self.admin)
        response = self.client.put(
            f"/product/{self.current.id}/related/manage/",
            {"product_ids": [self.current.id]},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cannot_relate_unknown_product(self):
        self.client.force_authenticate(self.admin)
        response = self.client.put(
            f"/product/{self.current.id}/related/manage/",
            {"product_ids": [999999]},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class SingleProductAddTests(APITestCase):
    """The admin "Add product" screen must save everything in one call."""

    def setUp(self):
        self.brand = Brand.objects.create(name="Makita")
        self.admin = User.objects.create_user(
            username="warehouse",
            email="warehouse@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.filter(user=self.admin).update(role=Profile.Role.ADMIN)
        self.client.force_authenticate(self.admin)
        self.media_dir = tempfile.mkdtemp()

    def add(self, payload, files=None):
        data = {"product": json.dumps(payload)}
        if files:
            data.update(files)
        return self.client.post("/product/add/", data, format="multipart")

    def test_create_with_typed_category_and_defaults(self):
        response = self.add(
            {
                "name": "Impact Drill 13mm",
                "brand": self.brand.id,
                "description": "650W impact drill",
                "category_names": ["Power Tools"],
                "stock": 12,
                "price": {"mrp": "2500"},
            }
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product = Product.objects.get(id=response.data["product_id"])
        self.assertEqual(product.sku, response.data["sku"])
        self.assertTrue(product.sku.startswith("YS-"))
        self.assertEqual(product.categories.get().name, "Power Tools")
        # Selling price falls back to MRP and the discount is derived.
        self.assertEqual(product.price.selling_price, 2500)
        self.assertEqual(product.price.discount_rate, 0)

    def test_discount_is_calculated_when_selling_price_is_lower(self):
        response = self.add(
            {
                "name": "Angle Grinder",
                "brand": self.brand.id,
                "price": {"mrp": "2000", "selling_price": "1500"},
            }
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product = Product.objects.get(id=response.data["product_id"])
        self.assertEqual(product.price.discount_rate, 25)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_images_are_saved_in_the_same_request(self):
        photo = SimpleUploadedFile("drill.gif", TINY_GIF, content_type="image/gif")

        response = self.add(
            {
                "name": "Drill with picture",
                "brand": self.brand.id,
                "price": {"mrp": "999"},
            },
            files={"images": [photo]},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product = Product.objects.get(id=response.data["product_id"])
        image = product.images.get()
        self.assertTrue(image.is_primary)
        self.assertEqual(product.thumbnail_id, image.id)
        self.assertEqual(len(response.data["images"]), 1)

    def test_plain_json_body_is_accepted(self):
        response = self.client.post(
            "/product/add/",
            {
                "name": "Plain JSON product",
                "brand": self.brand.id,
                "stock": 2,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(Product.objects.filter(name="Plain JSON product").exists())

    def test_duplicate_sku_is_rejected_with_a_field_error(self):
        Product.objects.create(
            name="First", brand=self.brand, sku="DUPLICATE-1", stock=1
        )

        response = self.add(
            {
                "name": "Second",
                "brand": self.brand.id,
                "sku": "DUPLICATE-1",
            }
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("sku", response.data["errors"])

    def test_blank_sku_is_generated(self):
        response = self.add(
            {"name": "No SKU product", "brand": self.brand.id, "sku": ""}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product = Product.objects.get(id=response.data["product_id"])
        self.assertTrue(product.sku)

    def test_update_replaces_categories(self):
        product = Product.objects.create(
            name="Old", brand=self.brand, stock=1
        )
        old = Category.objects.create(name="Old Category")
        new = Category.objects.create(name="New Category")
        product.categories.add(old)

        response = self.client.put(
            f"/product/{product.id}/",
            {"product": {"name": "Old", "category_ids": [new.id]}},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(list(product.categories.all()), [new])

    def test_category_creation_is_case_insensitive(self):
        existing = Category.objects.create(name="Power Tools")

        response = self.client.post(
            "/product/category/", {"name": "power tools"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["category"]["id"], existing.id)
        self.assertEqual(Category.objects.count(), 1)
