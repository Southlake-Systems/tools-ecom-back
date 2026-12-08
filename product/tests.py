from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from brands.models import Brand

from .excel.import_engine import process_row
from .models.category import Category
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
