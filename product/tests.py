from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from brands.models import Brand

from .models.product import Product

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
