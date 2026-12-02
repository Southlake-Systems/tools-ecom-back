from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from brands.models import Brand
from cart.models import Cart, CartItem
from customers.models import Address
from product.models.product import Product, ProductPrice

from .models import Order, ReturnRequest, StockMovement, StockReservation
from .services import (
    InsufficientStock,
    available_stock,
    cancel_order,
    create_order,
    expire_reservations,
    mark_paid,
    transition_order,
)
from .tasks import send_order_confirmation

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
        self.assertEqual(reservation.status, StockReservation.Status.COMMITTED)
        self.assertEqual(reservation.quantity, 2)
        self.product.refresh_from_db()
        self.assertEqual(available_stock(self.product), 8)
        self.assertEqual(self.product.stock, 8)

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
            payment_method=Order.PaymentMethod.RAZORPAY,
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


class CheckoutFlowTests(APITestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Makita")
        self.product = Product.objects.create(
            name="Angle Grinder",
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

    def _order_payload(self, **overrides):
        payload = {
            "address_id": self.address.id,
            "fulfillment_type": "local_delivery",
            "payment_method": "cod",
            "customer_note": "Call before delivery",
            "idempotency_key": "checkout-key-1",
        }
        payload.update(overrides)
        return payload

    def test_checkout_options(self):
        response = self.client.post(
            "/orders/checkout/options/",
            {"address_id": self.address.id},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        types = [option["type"] for option in response.data["options"]]
        self.assertIn("local_delivery", types)
        self.assertIn("courier", types)
        self.assertIn("pickup", types)

        local = next(
            option
            for option in response.data["options"]
            if option["type"] == "local_delivery"
        )
        self.assertEqual(local["fee"], "50.00")

    def test_checkout_quote(self):
        response = self.client.post(
            "/orders/checkout/quote/",
            self._order_payload(),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["subtotal"], "200.00")
        self.assertEqual(response.data["shipping_total"], "50.00")
        self.assertEqual(response.data["cod_fee"], "0.00")
        self.assertEqual(response.data["grand_total"], "250.00")

    def test_place_cod_order_clears_cart_and_reserves_stock(self):
        response = self.client.post(
            "/orders/", self._order_payload(), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], Order.Status.PROCESSING)
        self.assertEqual(
            response.data["payment_status"], Order.PaymentStatus.COD_PENDING
        )
        self.assertEqual(response.data["grand_total"], "250.00")

        order = Order.objects.get(number=response.data["number"])
        self.assertEqual(order.items.count(), 1)
        self.assertEqual(order.items.first().product_name, "Angle Grinder")
        self.assertEqual(order.shipping_pincode, "691001")
        self.assertEqual(
            order.stock_reservations.get().status,
            StockReservation.Status.COMMITTED,
        )
        self.assertEqual(order.stock_reservations.get().quantity, 2)
        self.product.refresh_from_db()
        self.assertEqual(available_stock(self.product), 8)
        self.assertEqual(self.cart.items.count(), 0)

    def test_checkout_is_idempotent(self):
        first = self.client.post(
            "/orders/", self._order_payload(), format="json"
        )
        second = self.client.post(
            "/orders/", self._order_payload(), format="json"
        )

        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(first.data["number"], second.data["number"])
        self.assertEqual(Order.objects.count(), 1)

    def test_checkout_rejects_insufficient_stock(self):
        self.product.stock = 1
        self.product.save(update_fields=["stock"])

        response = self.client.post(
            "/orders/", self._order_payload(), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.cart.items.count(), 1)

    def test_order_list_and_detail(self):
        created = self.client.post(
            "/orders/", self._order_payload(), format="json"
        ).data

        listing = self.client.get("/orders/")
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(len(listing.data["response"]), 1)

        detail = self.client.get(f"/orders/{created['number']}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data["number"], created["number"])

    def test_invoice_pdf(self):
        created = self.client.post(
            "/orders/", self._order_payload(), format="json"
        ).data

        response = self.client.get(f"/orders/{created['number']}/invoice/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_other_customer_cannot_download_invoice(self):
        created = self.client.post(
            "/orders/", self._order_payload(), format="json"
        ).data

        other = User.objects.create_user(
            username="other@example.com",
            email="other@example.com",
            password="x",
        )
        self.client.force_authenticate(other)

        response = self.client.get(f"/orders/{created['number']}/invoice/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        ORDER_NOTIFICATION_EMAIL="staff@example.com",
    )
    def test_order_confirmation_email(self):
        order = create_order(
            customer=self.customer,
            items=[{"product_id": self.product.id, "quantity": 1}],
            shipping_address=self.address,
            payment_method=Order.PaymentMethod.COD,
        )
        mail.outbox = []

        send_order_confirmation(order.pk)

        self.assertEqual(len(mail.outbox), 2)
        recipients = [email.to[0] for email in mail.outbox]
        self.assertIn("buyer@example.com", recipients)
        self.assertIn("staff@example.com", recipients)
        self.assertIn(order.number, mail.outbox[0].subject)


class AdminOrderTests(APITestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")
        self.product = Product.objects.create(
            name="Impact Drill",
            brand=self.brand,
            stock=10,
            gst_rate=Decimal("18.00"),
        )
        ProductPrice.objects.create(
            product=self.product,
            mrp=Decimal("120.00"),
            selling_price=Decimal("100.00"),
            discount_rate=Decimal("16.67"),
        )

        self.customer_user = User.objects.create_user(
            username="buyer@example.com",
            email="buyer@example.com",
            password="x",
        )
        self.customer = self.customer_user.customer_profile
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
        self.order = create_order(
            customer=self.customer,
            items=[{"product_id": self.product.id, "quantity": 1}],
            shipping_address=self.address,
            payment_method=Order.PaymentMethod.COD,
        )

        self.admin = User.objects.create_user(
            username="admin",
            email="admin@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.filter(user=self.admin).update(role=Profile.Role.ADMIN)

        self.viewer = User.objects.create_user(
            username="viewer",
            email="viewer@example.com",
            password="x",
            is_staff=True,
        )

    def test_customer_cannot_access_admin_orders(self):
        self.client.force_authenticate(self.customer_user)
        response = self.client.get("/orders/admin/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_list_and_read_orders(self):
        self.client.force_authenticate(self.admin)

        listing = self.client.get("/orders/admin/")
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(listing.data["count"], 1)
        self.assertEqual(
            listing.data["results"][0]["customer_email"], "buyer@example.com"
        )

        detail = self.client.get(f"/orders/admin/{self.order.pk}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data["customer_name"], "Test Buyer")

    def test_admin_moves_order_through_fulfillment(self):
        self.client.force_authenticate(self.admin)
        url = f"/orders/admin/{self.order.pk}/status/"

        for target in ["packed", "shipped", "out_for_delivery", "delivered"]:
            response = self.client.patch(
                url, {"status": target, "note": f"Moved to {target}"}, format="json"
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(response.data["status"], target)

        self.order.refresh_from_db()
        self.assertIsNotNone(self.order.delivered_at)

    def test_invalid_transition_is_rejected(self):
        self.client.force_authenticate(self.admin)
        response = self.client.patch(
            f"/orders/admin/{self.order.pk}/status/",
            {"status": "delivered"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_viewer_can_read_but_not_write(self):
        self.client.force_authenticate(self.viewer)

        listing = self.client.get("/orders/admin/")
        self.assertEqual(listing.status_code, status.HTTP_200_OK)

        response = self.client.patch(
            f"/orders/admin/{self.order.pk}/status/",
            {"status": "packed"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_creates_shipment_and_tracking_events(self):
        self.client.force_authenticate(self.admin)
        url = f"/orders/admin/{self.order.pk}/shipment/"

        response = self.client.post(
            url,
            {
                "carrier": "Shiprocket",
                "service": "Surface",
                "tracking_number": "AWB123",
                "status": "picked_up",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        shipment = response.data["shipment"]
        self.assertEqual(shipment["carrier"], "Shiprocket")
        self.assertEqual(shipment["status"], "picked_up")
        self.assertIsNotNone(shipment["shipped_at"])

        event = self.client.post(
            f"{url}events/",
            {"status": "in_transit", "location": "Kochi", "note": "Reached hub"},
            format="json",
        )
        self.assertEqual(event.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(event.data["shipment"]["events"]), 2)

        self.client.force_authenticate(self.customer_user)
        detail = self.client.get(f"/orders/{self.order.number}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data["shipment"]["tracking_number"], "AWB123")
        self.assertEqual(
            detail.data["shipment"]["events"][-1]["location"], "Kochi"
        )

    def test_customer_cannot_update_shipment(self):
        self.client.force_authenticate(self.customer_user)
        response = self.client.post(
            f"/orders/admin/{self.order.pk}/shipment/",
            {"carrier": "Fake"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_viewer_cannot_update_shipment(self):
        self.client.force_authenticate(self.viewer)
        response = self.client.post(
            f"/orders/admin/{self.order.pk}/shipment/",
            {"carrier": "Fake"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class ReturnTests(APITestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Bosch")
        self.product = Product.objects.create(
            name="Impact Drill",
            brand=self.brand,
            stock=10,
            gst_rate=Decimal("18.00"),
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

        self.admin = User.objects.create_user(
            username="admin",
            email="admin@example.com",
            password="x",
            is_staff=True,
        )
        Profile.objects.filter(user=self.admin).update(role=Profile.Role.ADMIN)
        self.viewer = User.objects.create_user(
            username="viewer",
            email="viewer@example.com",
            password="x",
            is_staff=True,
        )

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

    def _request_return(self, order, quantity=1):
        item = order.items.first()
        return self.client.post(
            f"/orders/{order.number}/returns/",
            {
                "items": [{"order_item_id": item.id, "quantity": quantity}],
                "reason": "Damaged in transit",
                "note": "Handle fell off",
            },
            format="json",
        )

    def test_cannot_return_before_delivery(self):
        order = create_order(
            customer=self.customer,
            items=[{"product_id": self.product.id, "quantity": 1}],
            shipping_address=self.address,
        )
        self.client.force_authenticate(self.user)
        response = self._request_return(order)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_customer_can_request_return(self):
        order = self._delivered_order()
        self.client.force_authenticate(self.user)

        detail = self.client.get(f"/orders/{order.number}/")
        self.assertTrue(detail.data["can_return"])
        self.assertEqual(len(detail.data["returnable_items"]), 1)

        response = self._request_return(order)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], ReturnRequest.Status.REQUESTED)
        self.assertEqual(len(response.data["items"]), 1)
        self.assertEqual(ReturnRequest.objects.count(), 1)

    def test_return_quantity_cannot_exceed_purchase(self):
        order = self._delivered_order()
        self.client.force_authenticate(self.user)
        response = self._request_return(order, quantity=2)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_only_one_active_return(self):
        order = self._delivered_order()
        self.client.force_authenticate(self.user)
        self._request_return(order)
        second = self._request_return(order)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_receives_and_refunds_return(self):
        order = self._delivered_order()
        self.client.force_authenticate(self.user)
        created = self._request_return(order).data

        self.client.force_authenticate(self.admin)
        listing = self.client.get("/orders/admin/returns/")
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(listing.data["count"], 1)

        url = f"/orders/admin/returns/{created['id']}/"
        for target in ["approved", "pickup_scheduled", "received"]:
            response = self.client.patch(
                url, {"status": target}, format="json"
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

        response = self.client.patch(
            url,
            {"status": "refunded", "refund_amount": "150.00"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], ReturnRequest.Status.REFUNDED)

        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.REFUNDED)

    def test_customer_cannot_access_admin_returns(self):
        self.client.force_authenticate(self.user)
        response = self.client.get("/orders/admin/returns/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_viewer_cannot_update_return(self):
        order = self._delivered_order()
        self.client.force_authenticate(self.user)
        created = self._request_return(order).data

        self.client.force_authenticate(self.viewer)
        response = self.client.patch(
            f"/orders/admin/returns/{created['id']}/",
            {"status": "approved"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
