from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Address, CustomerProfile

User = get_user_model()

GOOGLE_PAYLOAD = {
    "iss": "accounts.google.com",
    "email": "buyer@example.com",
    "email_verified": True,
    "sub": "google-sub-123",
    "name": "Test Buyer",
    "given_name": "Test",
    "family_name": "Buyer",
    "picture": "https://example.com/avatar.png",
}


@override_settings(GOOGLE_OAUTH_CLIENT_ID="test-client-id")
class GoogleLoginTests(APITestCase):
    @patch("customers.views.id_token.verify_oauth2_token")
    def test_google_login_creates_customer(self, verify):
        verify.return_value = GOOGLE_PAYLOAD

        response = self.client.post(
            "/customer/auth/google/",
            {"credential": "fake-google-credential"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["customer"]["email"], "buyer@example.com")

        user = User.objects.get(email="buyer@example.com")
        self.assertFalse(user.is_staff)
        self.assertTrue(hasattr(user, "customer_profile"))
        self.assertEqual(user.customer_profile.google_sub, "google-sub-123")
        self.assertEqual(user.profile.role, "customer")

    @patch("customers.views.id_token.verify_oauth2_token")
    def test_google_login_is_idempotent(self, verify):
        verify.return_value = GOOGLE_PAYLOAD

        self.client.post(
            "/customer/auth/google/",
            {"credential": "fake"},
            format="json",
        )
        self.client.post(
            "/customer/auth/google/",
            {"credential": "fake"},
            format="json",
        )

        self.assertEqual(User.objects.filter(email="buyer@example.com").count(), 1)
        self.assertEqual(CustomerProfile.objects.count(), 1)

    @patch("customers.views.id_token.verify_oauth2_token")
    def test_staff_email_cannot_customer_login(self, verify):
        User.objects.create_user(
            username="staff",
            email="staff@example.com",
            password="x",
            is_staff=True,
        )
        verify.return_value = {**GOOGLE_PAYLOAD, "email": "staff@example.com"}

        response = self.client.post(
            "/customer/auth/google/",
            {"credential": "fake"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    @patch("customers.views.id_token.verify_oauth2_token")
    def test_invalid_google_credential_is_rejected(self, verify):
        verify.side_effect = ValueError("bad token")

        response = self.client.post(
            "/customer/auth/google/",
            {"credential": "fake"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class CustomerAddressTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="buyer@example.com",
            email="buyer@example.com",
            password="x",
        )
        self.profile = self.user.customer_profile
        self.client.force_authenticate(self.user)

    def _payload(self, **overrides):
        data = {
            "label": "home",
            "contact_name": "Test Buyer",
            "phone": "+91 99999 99999",
            "line1": "12 Main Street",
            "city": "Kollam",
            "state": "Kerala",
            "pincode": "691001",
        }
        data.update(overrides)
        return data

    def test_first_address_becomes_default(self):
        response = self.client.post(
            "/customer/addresses/", self._payload(), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data["is_default"])

    def test_second_address_is_not_default(self):
        self.client.post("/customer/addresses/", self._payload(), format="json")
        response = self.client.post(
            "/customer/addresses/",
            self._payload(line1="99 Second Street"),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertFalse(response.data["is_default"])
        self.assertEqual(self.profile.addresses.filter(is_default=True).count(), 1)

    def test_set_default_unsets_previous(self):
        first = self.client.post(
            "/customer/addresses/", self._payload(), format="json"
        ).data
        second = self.client.post(
            "/customer/addresses/",
            self._payload(line1="99 Second Street"),
            format="json",
        ).data

        response = self.client.post(
            f"/customer/addresses/{second['id']}/default/", format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.assertFalse(Address.objects.get(pk=first["id"]).is_default)
        self.assertTrue(Address.objects.get(pk=second["id"]).is_default)

    def test_deleting_default_promotes_another(self):
        first = self.client.post(
            "/customer/addresses/", self._payload(), format="json"
        ).data
        second = self.client.post(
            "/customer/addresses/",
            self._payload(line1="99 Second Street"),
            format="json",
        ).data

        response = self.client.delete(
            f"/customer/addresses/{first['id']}/"
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertTrue(Address.objects.get(pk=second["id"]).is_default)

    def test_invalid_pincode_rejected(self):
        response = self.client.post(
            "/customer/addresses/",
            self._payload(pincode="123"),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_customer_cannot_see_another_customers_address(self):
        other = User.objects.create_user(
            username="other@example.com",
            email="other@example.com",
            password="x",
        )
        address = Address.objects.create(
            customer=other.customer_profile,
            contact_name="Other",
            phone="+91 88888 88888",
            line1="1 Other Road",
            city="Kochi",
            state="Kerala",
            pincode="682001",
            is_default=True,
        )

        response = self.client.get(f"/customer/addresses/{address.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
