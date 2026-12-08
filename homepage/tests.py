from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from brands.models import Brand
from customers.models import CustomerProfile
from orders.models import Order, OrderItem
from product.models.category import Category
from product.models.product import Product, ProductPrice

from .models import HomeSection, SectionProduct
from .services import (
    resolve_brands,
    resolve_categories,
    resolve_products,
)

User = get_user_model()


def make_product(name, brand, price, mrp=None, stock=5, created_at=None):
    product = Product.objects.create(name=name, brand=brand, stock=stock)
    ProductPrice.objects.create(
        product=product,
        mrp=mrp if mrp is not None else price,
        selling_price=price,
        discount_rate=0,
    )
    if created_at:
        Product.objects.filter(pk=product.pk).update(created_at=created_at)
    return product


class SectionResolutionTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="Makita")
        self.other_brand = Brand.objects.create(name="Bosch")
        self.category = Category.objects.create(name="Drills", slug="drills")

        now = timezone.now()
        self.p1 = make_product(
            "Old Drill", self.brand, 500, mrp=1000, created_at=now - timedelta(days=3)
        )
        self.p2 = make_product(
            "New Drill", self.brand, 800, mrp=1000, created_at=now - timedelta(days=1)
        )
        self.p3 = make_product(
            "Full Price Drill", self.brand, 1000, mrp=1000, created_at=now
        )
        self.p4 = make_product(
            "Bosch Grinder",
            self.other_brand,
            2500,
            mrp=3000,
            created_at=now - timedelta(days=5),
        )

        for product in [self.p1, self.p2, self.p3]:
            product.categories.add(self.category)

    def section(self, **overrides):
        payload = {
            "title": "Test section",
            "section_type": HomeSection.SectionType.PRODUCTS,
            "source": HomeSection.Source.MANUAL,
            "limit": 10,
            "is_active": True,
        }
        payload.update(overrides)
        return HomeSection.objects.create(**payload)

    def test_manual_products_keep_admin_order(self):
        section = self.section(source=HomeSection.Source.MANUAL)
        SectionProduct.objects.create(section=section, product=self.p3, position=0)
        SectionProduct.objects.create(section=section, product=self.p1, position=1)

        names = [product.name for product in resolve_products(section)]
        self.assertEqual(names, ["Full Price Drill", "Old Drill"])

    def test_new_arrivals_are_newest_first(self):
        section = self.section(source=HomeSection.Source.NEW_ARRIVALS)
        names = [product.name for product in resolve_products(section)]
        self.assertEqual(
            names[:3], ["Full Price Drill", "New Drill", "Old Drill"]
        )

    def test_deals_are_ranked_by_discount_and_support_minimum(self):
        section = self.section(source=HomeSection.Source.DEALS)
        names = [product.name for product in resolve_products(section)]
        self.assertEqual(names[0], "Old Drill")
        self.assertIn("New Drill", names)
        self.assertNotIn("Full Price Drill", names)

        filtered = self.section(
            source=HomeSection.Source.DEALS, min_discount_percent=40
        )
        names = [product.name for product in resolve_products(filtered)]
        self.assertEqual(names, ["Old Drill"])

    def test_bestsellers_use_units_sold_and_ignore_cancelled_orders(self):
        customer_user = User.objects.create_user(
            username="buyer", email="buyer@example.com", password="x"
        )
        customer = customer_user.customer_profile
        customer.full_name = "Buyer"
        customer.save(update_fields=["full_name"])

        def order(number, product, quantity, status):
            order = Order.objects.create(
                number=number,
                customer=customer,
                shipping_contact_name="Buyer",
                shipping_phone="9999999999",
                shipping_line1="Street",
                shipping_city="Kollam",
                shipping_state="Kerala",
                shipping_pincode="691001",
                status=status,
            )
            OrderItem.objects.create(
                order=order,
                product=product,
                product_name=product.name,
                unit_price=product.price.selling_price,
                quantity=quantity,
                line_total=product.price.selling_price * quantity,
            )

        order("YS-1", self.p2, 5, Order.Status.DELIVERED)
        order("YS-2", self.p1, 2, Order.Status.DELIVERED)
        order("YS-3", self.p3, 10, Order.Status.CANCELLED)

        section = self.section(
            source=HomeSection.Source.BESTSELLERS, limit=4
        )
        names = [product.name for product in resolve_products(section)]
        self.assertEqual(names[0], "New Drill")
        self.assertEqual(names[1], "Old Drill")
        self.assertNotIn("Full Price Drill", names[:2])

    def test_category_source_and_secondary_sort(self):
        section = self.section(
            source=HomeSection.Source.CATEGORY,
            category=self.category,
            sort_by=HomeSection.ProductSort.PRICE_LOW,
        )
        names = [product.name for product in resolve_products(section)]
        self.assertEqual(names, ["Old Drill", "New Drill", "Full Price Drill"])

    def test_brand_source(self):
        section = self.section(
            source=HomeSection.Source.BRAND, brand=self.other_brand
        )
        names = [product.name for product in resolve_products(section)]
        self.assertEqual(names, ["Bosch Grinder"])

    def test_category_section_only_returns_categories_with_products(self):
        empty = Category.objects.create(name="Empty", slug="empty")
        section = self.section(
            section_type=HomeSection.SectionType.CATEGORIES,
            source=HomeSection.Source.ALL,
        )

        names = [category.name for category in resolve_categories(section)]
        self.assertIn("Drills", names)
        self.assertNotIn("Empty", names)
        self.assertTrue(empty.is_active)

    def test_brand_section_manual_order(self):
        section = self.section(
            section_type=HomeSection.SectionType.BRANDS,
            source=HomeSection.Source.MANUAL,
        )
        section.section_brands.create(brand=self.other_brand, position=0)
        section.section_brands.create(brand=self.brand, position=1)

        names = [brand.name for brand in resolve_brands(section)]
        self.assertEqual(names, ["Bosch", "Makita"])


class HomeSectionApiTests(APITestCase):
    def setUp(self):
        HomeSection.objects.all().delete()
        self.brand = Brand.objects.create(name="Makita")
        self.product = make_product("Drill", self.brand, 500, mrp=1000)

        self.admin = User.objects.create_user(
            username="admin", email="admin@example.com", password="x", is_staff=True
        )
        Profile.objects.update_or_create(
            user=self.admin, defaults={"role": Profile.Role.ADMIN}
        )

    def test_public_endpoint_returns_only_active_sections(self):
        HomeSection.objects.create(
            title="Visible",
            section_type=HomeSection.SectionType.PRODUCTS,
            source=HomeSection.Source.MANUAL,
            is_active=True,
            order=2,
        )
        HomeSection.objects.create(
            title="Hidden",
            section_type=HomeSection.SectionType.PRODUCTS,
            source=HomeSection.Source.MANUAL,
            is_active=False,
            order=1,
        )

        response = self.client.get("/home/all/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([row["title"] for row in response.data], ["Visible"])

    def test_admin_list_includes_inactive_and_manual_ids(self):
        section = HomeSection.objects.create(
            title="Manual",
            section_type=HomeSection.SectionType.PRODUCTS,
            source=HomeSection.Source.MANUAL,
            is_active=False,
        )
        SectionProduct.objects.create(
            section=section, product=self.product, position=0
        )

        self.client.force_authenticate(self.admin)
        response = self.client.get("/home/all/?include_inactive=true")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data[0]["manual_product_ids"], [self.product.id])

    def test_admin_can_create_section_with_manual_order(self):
        second = make_product("Second", self.brand, 700)

        self.client.force_authenticate(self.admin)
        response = self.client.post(
            "/home/sections/create/",
            {
                "title": "Featured",
                "section_type": "products",
                "source": "manual",
                "layout": "rail",
                "limit": 4,
                "is_active": True,
                "product_ids": [second.id, self.product.id],
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        section = HomeSection.objects.get(title="Featured")
        self.assertEqual(
            list(
                section.section_products.order_by("position").values_list(
                    "product_id", flat=True
                )
            ),
            [second.id, self.product.id],
        )

    def test_admin_can_update_section_visibility_and_order(self):
        section = HomeSection.objects.create(
            title="Manual",
            section_type=HomeSection.SectionType.PRODUCTS,
            source=HomeSection.Source.MANUAL,
            is_active=False,
        )

        self.client.force_authenticate(self.admin)
        response = self.client.patch(
            f"/home/sections/update/{section.id}/",
            {"is_active": True, "title": "Renamed"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        section.refresh_from_db()
        self.assertTrue(section.is_active)
        self.assertEqual(section.title, "Renamed")

    def test_viewer_cannot_write_sections(self):
        viewer = User.objects.create_user(
            username="viewer", email="viewer@example.com", password="x", is_staff=True
        )
        Profile.objects.update_or_create(
            user=viewer, defaults={"role": Profile.Role.VIEWER}
        )

        self.client.force_authenticate(viewer)
        response = self.client.post(
            "/home/sections/create/",
            {"title": "Nope", "section_type": "products", "source": "manual"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
