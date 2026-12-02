from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from brands.models import Brand
from cart.models import Cart, CartItem
from customers.models import Address
from orders.models import Order
from orders.services import create_order
from product.models.category import Category
from product.models.product import Product, ProductPrice

from .models import Coupon, CouponRedemption

User = get_user_model()


class CouponTests(APITestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")
        self.other_brand = Brand.objects.create(name="Makita")
        self.category = Category.objects.create(name="Power Tools")
        self.product = Product.objects.create(
            name="Impact Drill",
            brand=self.brand,
            stock=20,
            gst_rate=Decimal("18.00"),
            price_includes_tax=True,
        )
        self.product.categories.add(self.category)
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
        self.cart = Cart.objects.create(customer=self.customer)
        CartItem.objects.create(cart=self.cart, product=self.product, quantity=2)

        self.client.force_authenticate(self.user)

    def _coupon(self, **overrides):
        data = {
            "code": "SAVE10",
            "discount_type": Coupon.DiscountType.PERCENTAGE,
            "value": Decimal("10.00"),
            "min_order_amount": Decimal("0.00"),
            "per_user_limit": 1,
            "is_active": True,
        }
        data.update(overrides)
        return Coupon.objects.create(**data)

    def _validate(self, code="SAVE10", **extra):
        payload = {"code": code, **extra}
        return self.client.post("/coupons/validate/", payload, format="json")

    def test_percentage_coupon(self):
        self._coupon()
        response = self._validate()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["discount_total"], "20.00")
        self.assertEqual(response.data["code"], "SAVE10")

    def test_fixed_coupon_cannot_exceed_cart(self):
        self._coupon(
            discount_type=Coupon.DiscountType.FIXED, value=Decimal("500.00")
        )
        response = self._validate()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["discount_total"], "200.00")

    def test_max_discount_cap(self):
        self._coupon(
            value=Decimal("50.00"),
            max_discount_amount=Decimal("25.00"),
        )
        response = self._validate()
        self.assertEqual(response.data["discount_total"], "25.00")

    def test_minimum_order(self):
        self._coupon(min_order_amount=Decimal("500.00"))
        response = self._validate()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Add items worth", response.data["detail"])

    def test_expired_coupon(self):
        self._coupon(valid_until=timezone.now() - timedelta(days=1))
        response = self._validate()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_scope_mismatch(self):
        coupon = self._coupon()
        coupon.brands.add(self.other_brand)
        response = self._validate()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_brand_scope_match(self):
        coupon = self._coupon()
        coupon.brands.add(self.brand)
        response = self._validate()
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_cod_exclusion(self):
        self._coupon(cod_allowed=False)
        response = self._validate(payment_method="cod")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_first_order_only(self):
        self._coupon(first_order_only=True)
        create_order(
            customer=self.customer,
            items=[{"product_id": self.product.id, "quantity": 1}],
            shipping_address=self.address,
        )
        response = self._validate()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("first order", response.data["detail"])

    def test_checkout_quote_applies_coupon(self):
        self._coupon()
        response = self.client.post(
            "/orders/checkout/quote/",
            {
                "address_id": self.address.id,
                "fulfillment_type": "local_delivery",
                "payment_method": "cod",
                "coupon_code": "SAVE10",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["subtotal"], "200.00")
        self.assertEqual(response.data["discount_total"], "20.00")
        self.assertEqual(response.data["coupon_code"], "SAVE10")
        self.assertEqual(response.data["grand_total"], "230.00")

    def test_order_records_redemption_once(self):
        coupon = self._coupon()
        payload = {
            "address_id": self.address.id,
            "fulfillment_type": "local_delivery",
            "payment_method": "cod",
            "coupon_code": "SAVE10",
            "idempotency_key": "coupon-order-1",
        }

        first = self.client.post("/orders/", payload, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(first.data["discount_total"], "20.00")
        self.assertEqual(first.data["coupon_code"], "SAVE10")

        second = self.client.post("/orders/", payload, format="json")
        self.assertEqual(second.status_code, status.HTTP_200_OK)

        coupon.refresh_from_db()
        self.assertEqual(coupon.used_count, 1)
        self.assertEqual(CouponRedemption.objects.count(), 1)
        self.assertEqual(Order.objects.count(), 1)

    def test_usage_limit_is_enforced(self):
        self._coupon(usage_limit=1)
        self.client.post(
            "/orders/",
            {
                "address_id": self.address.id,
                "fulfillment_type": "local_delivery",
                "payment_method": "cod",
                "coupon_code": "SAVE10",
                "idempotency_key": "coupon-order-2",
            },
            format="json",
        )

        # Add a fresh cart for a second attempt.
        CartItem.objects.create(cart=self.cart, product=self.product, quantity=1)
        response = self._validate()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("usage limit", response.data["detail"])
