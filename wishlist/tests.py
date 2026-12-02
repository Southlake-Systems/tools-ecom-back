from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from brands.models import Brand
from product.models.product import Product, ProductPrice

from .models import WishlistItem

User = get_user_model()


class WishlistTests(APITestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")
        self.product = Product.objects.create(
            name="Impact Drill", brand=self.brand, stock=10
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

    def test_requires_authentication(self):
        self.client.force_authenticate(None)
        response = self.client.get("/wishlist/")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_toggle_adds_and_removes(self):
        first = self.client.post(
            "/wishlist/toggle/",
            {"product_id": self.product.id},
            format="json",
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertTrue(first.data["wishlisted"])
        self.assertEqual(WishlistItem.objects.count(), 1)

        second = self.client.post(
            "/wishlist/toggle/",
            {"product_id": self.product.id},
            format="json",
        )
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertFalse(second.data["wishlisted"])
        self.assertEqual(WishlistItem.objects.count(), 0)

    def test_list_returns_product_details(self):
        WishlistItem.objects.create(
            customer=self.user.customer_profile, product=self.product
        )
        response = self.client.get("/wishlist/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["response"]), 1)
        self.assertEqual(
            response.data["response"][0]["product"]["name"], "Impact Drill"
        )

    def test_cannot_add_inactive_product(self):
        self.product.is_active = False
        self.product.save(update_fields=["is_active"])
        response = self.client.post(
            "/wishlist/toggle/",
            {"product_id": self.product.id},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_wishlist_is_private(self):
        WishlistItem.objects.create(
            customer=self.user.customer_profile, product=self.product
        )
        other = User.objects.create_user(
            username="other@example.com",
            email="other@example.com",
            password="x",
        )
        self.client.force_authenticate(other)
        response = self.client.get("/wishlist/")
        self.assertEqual(response.data["response"], [])
