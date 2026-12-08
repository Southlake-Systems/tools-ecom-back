from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from brands.models import Brand

from .excel.import_engine import process_row
from .models.product import Product, ProductPrice

User = get_user_model()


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
