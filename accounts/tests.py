from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

User = get_user_model()


class StaffLoginTests(APITestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="staff",
            email="staff@example.com",
            password="strong-pass-123",
            is_staff=True,
        )
        self.customer = User.objects.create_user(
            username="buyer@example.com",
            email="buyer@example.com",
            password="strong-pass-123",
        )

    def test_staff_can_login(self):
        response = self.client.post(
            "/auth/login/",
            {"username": "staff", "password": "strong-pass-123"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["role"], "viewer")
        self.assertTrue(response.data["is_staff"])
        self.assertIn("access", response.data)

    def test_customer_cannot_use_admin_login(self):
        response = self.client.post(
            "/auth/login/",
            {"username": "buyer@example.com", "password": "strong-pass-123"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_me_returns_staff_flag(self):
        self.client.force_authenticate(self.staff)
        response = self.client.get("/auth/me/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["is_staff"])
        self.assertEqual(response.data["role"], "viewer")
