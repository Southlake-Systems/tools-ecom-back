from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from brands.models import Brand
from product.models.product import Product, ProductPrice

User = get_user_model()


class CartTests(APITestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")
        self.product = Product.objects.create(
            name="Impact Drill",
            brand=self.brand,
            stock=10,
            gst_rate=Decimal("18.00"),
            price_includes_tax=True,
        )
        ProductPrice.objects.create(
            product=self.product,
            mrp=Decimal("120.00"),
            selling_price=Decimal("100.00"),
            discount_rate=Decimal("16.67"),
        )
        self.user = User.objects.create_user(
            username="buyer@example.com",
            email="buyer@example.com",
            password="x",
        )
        self.client.force_authenticate(self.user)

    def _add(self, quantity=1, product_id=None):
        return self.client.post(
            "/cart/items/",
            {
                "product_id": product_id or self.product.id,
                "quantity": quantity,
            },
            format="json",
        )

    def test_cart_requires_authentication(self):
        self.client.force_authenticate(None)
        response = self.client.get("/cart/")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_empty_cart(self):
        response = self.client.get("/cart/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["item_count"], 0)
        self.assertEqual(response.data["items"], [])
        self.assertEqual(response.data["subtotal"], "0.00")

    def test_add_item_returns_server_totals(self):
        response = self._add(2)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["item_count"], 2)
        self.assertEqual(response.data["subtotal"], "200.00")
        # GST is included in the selling price.
        self.assertEqual(response.data["tax_total"], "30.50")
        self.assertEqual(response.data["grand_total"], "200.00")

        item = response.data["items"][0]
        self.assertEqual(item["quantity"], 2)
        self.assertEqual(item["unit_price"], "100.00")
        self.assertEqual(item["line_total"], "200.00")
        self.assertEqual(item["product"]["name"], "Impact Drill")

    def test_adding_same_product_accumulates(self):
        self._add(2)
        response = self._add(1)
        self.assertEqual(response.data["item_count"], 3)
        self.assertEqual(response.data["items"][0]["quantity"], 3)

    def test_cannot_exceed_available_stock(self):
        response = self._add(11)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Only 10", response.data["detail"])

    def test_update_quantity(self):
        self._add(1)
        item_id = self.client.get("/cart/").data["items"][0]["id"]

        response = self.client.patch(
            f"/cart/items/{item_id}/",
            {"quantity": 4},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["items"][0]["quantity"], 4)
        self.assertEqual(response.data["subtotal"], "400.00")

    def test_zero_quantity_removes_item(self):
        self._add(1)
        item_id = self.client.get("/cart/").data["items"][0]["id"]

        response = self.client.patch(
            f"/cart/items/{item_id}/",
            {"quantity": 0},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["items"], [])

    def test_delete_item(self):
        self._add(1)
        item_id = self.client.get("/cart/").data["items"][0]["id"]

        response = self.client.delete(f"/cart/items/{item_id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["items"], [])

    def test_inactive_product_cannot_be_added(self):
        self.product.is_active = False
        self.product.save(update_fields=["is_active"])

        response = self._add(1)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cart_is_private_to_customer(self):
        self._add(1)

        other = User.objects.create_user(
            username="other@example.com",
            email="other@example.com",
            password="x",
        )
        self.client.force_authenticate(other)

        response = self.client.get("/cart/")
        self.assertEqual(response.data["items"], [])

    def test_validate_cart(self):
        self._add(2)
        response = self.client.post("/cart/validate/", format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["valid"])
        self.assertEqual(response.data["issues"], [])
