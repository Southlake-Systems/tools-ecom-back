from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from brands.models import Brand
from customers.models import Address
from orders.models import Order
from orders.services import create_order, transition_order
from product.models.product import Product, ProductPrice

from .models import Review

User = get_user_model()


class ReviewTests(APITestCase):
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
        self.customer = self.user.customer_profile
        self.address = Address.objects.create(
            customer=self.customer,
            contact_name="Test Buyer",
            phone="+91 99999 99999",
            line1="12 Main Street",
            city="Kollam",
            state="Kerala",
            pincode="691001",
            is_default=True,
        )
        self.client.force_authenticate(self.user)

    def _delivered_order(self):
        order = create_order(
            customer=self.customer,
            items=[{"product_id": self.product.id, "quantity": 1}],
            shipping_address=self.address,
            payment_method=Order.PaymentMethod.COD,
        )
        for target in ["packed", "shipped", "out_for_delivery", "delivered"]:
            order = transition_order(order, target)
        return order

    def _create_review(self, **overrides):
        payload = {
            "rating": 5,
            "title": "Excellent drill",
            "body": "Strong and accurate for workshop use.",
        }
        payload.update(overrides)
        return self.client.post(
            f"/reviews/products/{self.product.id}/create/",
            payload,
            format="json",
        )

    def test_public_list_only_returns_approved(self):
        Review.objects.create(
            product=self.product,
            customer=self.customer,
            rating=5,
            body="Approved review",
            is_approved=True,
        )
        other = User.objects.create_user(
            username="other@example.com",
            email="other@example.com",
            password="x",
        )
        Review.objects.create(
            product=self.product,
            customer=other.customer_profile,
            rating=1,
            body="Pending review",
            is_approved=False,
        )

        response = self.client.get(f"/reviews/products/{self.product.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["review_count"], 1)
        self.assertEqual(response.data["average_rating"], 5.0)

    def test_review_requires_delivery(self):
        response = self._create_review()
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_verified_customer_can_review(self):
        self._delivered_order()
        response = self._create_review()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["review"]["rating"], 5)

        review = Review.objects.get(
            product=self.product, customer=self.customer
        )
        self.assertFalse(review.is_approved)
        self.assertIsNotNone(review.order_item)

    def test_only_one_review_per_product(self):
        self._delivered_order()
        self._create_review()
        second = self._create_review(rating=4)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    def test_eligibility(self):
        url = f"/reviews/products/{self.product.id}/eligibility/"

        before = self.client.get(url)
        self.assertFalse(before.data["can_review"])

        self._delivered_order()
        after = self.client.get(url)
        self.assertTrue(after.data["can_review"])

        self._create_review()
        reviewed = self.client.get(url)
        self.assertFalse(reviewed.data["can_review"])
        self.assertTrue(reviewed.data["has_reviewed"])
