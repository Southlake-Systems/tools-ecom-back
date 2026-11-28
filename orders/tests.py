from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from brands.models import Brand
from customers.models import Address
from product.models.product import Product, ProductPrice

from .models import Order, StockMovement, StockReservation
from .services import (
    InsufficientStock,
    available_stock,
    cancel_order,
    create_order,
    expire_reservations,
    mark_paid,
)

User = get_user_model()


class OrderFoundationTests(APITestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")
        self.product = Product.objects.create(
            name="Impact Drill",
            brand=self.brand,
            stock=10,
            gst_rate=Decimal("18.00"),
            price_includes_tax=True,
            weight_grams=1500,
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
        self.profile = self.user.customer_profile
        self.address = Address.objects.create(
            customer=self.profile,
            contact_name="Test Buyer",
            phone="+91 99999 99999",
            line1="12 Main Street",
            city="Kollam",
            state="Kerala",
            pincode="691001",
            is_default=True,
        )

    def _items(self, quantity=2):
        return [{"product_id": self.product.id, "quantity": quantity}]

    def test_product_gets_slug_and_sku(self):
        self.assertTrue(self.product.slug)
        self.assertTrue(self.product.sku.startswith("YS-"))

    def test_create_cod_order_reserves_stock_and_prices_tax(self):
        order = create_order(
            customer=self.profile,
            items=self._items(2),
            shipping_address=self.address,
            payment_method=Order.PaymentMethod.COD,
        )

        self.assertTrue(order.number.startswith("YS-"))
        self.assertEqual(order.status, Order.Status.PROCESSING)
        self.assertEqual(order.payment_status, Order.PaymentStatus.COD_PENDING)
        self.assertEqual(order.subtotal, Decimal("200.00"))
        # GST is included in the selling price, so it is informational only.
        self.assertEqual(order.tax_total, Decimal("30.50"))
        self.assertEqual(order.grand_total, Decimal("200.00"))

        self.assertEqual(order.items.count(), 1)
        self.assertEqual(order.items.first().product_name, "Impact Drill")
        self.assertEqual(order.shipping_pincode, "691001")

        reservation = order.stock_reservations.get()
        self.assertEqual(reservation.status, StockReservation.Status.HELD)
        self.assertEqual(reservation.quantity, 2)
        self.assertEqual(available_stock(self.product), 8)

    def test_order_items_are_immutable_snapshots(self):
        order = create_order(
            customer=self.profile,
            items=self._items(1),
            shipping_address=self.address,
        )

        self.product.name = "Renamed Drill"
        self.product.price.selling_price = Decimal("999.00")
        self.product.price.save()
        self.product.save()

        item = order.items.get()
        self.assertEqual(item.product_name, "Impact Drill")
        self.assertEqual(item.unit_price, Decimal("100.00"))

    def test_idempotency_key_returns_existing_order(self):
        first = create_order(
            customer=self.profile,
            items=self._items(1),
            shipping_address=self.address,
            idempotency_key="checkout-key-1",
        )
        second = create_order(
            customer=self.profile,
            items=self._items(1),
            shipping_address=self.address,
            idempotency_key="checkout-key-1",
        )

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(StockReservation.objects.count(), 1)

    def test_insufficient_stock_rolls_back_order(self):
        with self.assertRaises(InsufficientStock):
            create_order(
                customer=self.profile,
                items=self._items(11),
                shipping_address=self.address,
            )

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(StockReservation.objects.count(), 0)

    def test_mark_paid_commits_stock(self):
        order = create_order(
            customer=self.profile,
            items=self._items(2),
            shipping_address=self.address,
            payment_method=Order.PaymentMethod.RAZORPAY,
        )
        self.assertEqual(order.status, Order.Status.PENDING_PAYMENT)

        mark_paid(order)

        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)
        self.assertEqual(self.product.stock, 8)
        self.assertEqual(
            order.stock_reservations.get().status,
            StockReservation.Status.COMMITTED,
        )
        movement = StockMovement.objects.get(reference_id=order.number)
        self.assertEqual(movement.delta, -2)
        self.assertEqual(movement.quantity_after, 8)

    def test_cancel_committed_order_restocks(self):
        order = create_order(
            customer=self.profile,
            items=self._items(2),
            shipping_address=self.address,
            payment_method=Order.PaymentMethod.RAZORPAY,
        )
        mark_paid(order)
        cancel_order(order, reason="Customer changed mind")

        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(self.product.stock, 10)
        self.assertEqual(
            StockMovement.objects.filter(
                reference_id=order.number,
                reason=StockMovement.Reason.CANCELLATION,
            ).count(),
            1,
        )

    def test_cancel_unpaid_order_releases_reservation(self):
        order = create_order(
            customer=self.profile,
            items=self._items(2),
            shipping_address=self.address,
        )
        cancel_order(order)

        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(self.product.stock, 10)
        self.assertEqual(
            order.stock_reservations.get().status,
            StockReservation.Status.RELEASED,
        )

    def test_expired_reservations_free_stock(self):
        order = create_order(
            customer=self.profile,
            items=self._items(3),
            shipping_address=self.address,
        )
        self.assertEqual(available_stock(self.product), 7)

        order.stock_reservations.update(expires_at=timezone.now())
        expire_reservations()

        self.assertEqual(
            order.stock_reservations.get().status,
            StockReservation.Status.EXPIRED,
        )
        self.assertEqual(available_stock(self.product), 10)


class OrderApiTests(APITestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Makita")
        self.product = Product.objects.create(
            name="Angle Grinder", brand=self.brand, stock=5
        )
        ProductPrice.objects.create(
            product=self.product,
            mrp=Decimal("50.00"),
            selling_price=Decimal("40.00"),
            discount_rate=Decimal("20.00"),
        )

        self.user = User.objects.create_user(
            username="buyer@example.com",
            email="buyer@example.com",
            password="x",
        )
        self.address = Address.objects.create(
            customer=self.user.customer_profile,
            contact_name="Buyer",
            phone="+91 90000 00000",
            line1="1 Road",
            city="Kollam",
            state="Kerala",
            pincode="691001",
            is_default=True,
        )

        self.other = User.objects.create_user(
            username="other@example.com",
            email="other@example.com",
            password="x",
        )
        self.other_address = Address.objects.create(
            customer=self.other.customer_profile,
            contact_name="Other",
            phone="+91 91111 11111",
            line1="2 Road",
            city="Kochi",
            state="Kerala",
            pincode="682001",
            is_default=True,
        )

    def test_customer_only_sees_own_orders(self):
        mine = create_order(
            customer=self.user.customer_profile,
            items=[{"product_id": self.product.id, "quantity": 1}],
            shipping_address=self.address,
        )
        theirs = create_order(
            customer=self.other.customer_profile,
            items=[{"product_id": self.product.id, "quantity": 1}],
            shipping_address=self.other_address,
        )

        self.client.force_authenticate(self.user)
        response = self.client.get("/orders/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        numbers = [o["number"] for o in response.data["response"]]
        self.assertIn(mine.number, numbers)
        self.assertNotIn(theirs.number, numbers)

    def test_customer_cannot_read_another_order(self):
        theirs = create_order(
            customer=self.other.customer_profile,
            items=[{"product_id": self.product.id, "quantity": 1}],
            shipping_address=self.other_address,
        )

        self.client.force_authenticate(self.user)
        response = self.client.get(f"/orders/{theirs.number}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_customer_can_cancel_own_order(self):
        order = create_order(
            customer=self.user.customer_profile,
            items=[{"product_id": self.product.id, "quantity": 1}],
            shipping_address=self.address,
        )

        self.client.force_authenticate(self.user)
        response = self.client.post(
            f"/orders/{order.number}/cancel/",
            {"reason": "Changed my mind"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], Order.Status.CANCELLED)
