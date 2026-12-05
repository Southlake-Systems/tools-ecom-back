from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile

User = get_user_model()


class PanelUserManagementTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin-user",
            email="admin@example.com",
            password="StrongPass!2345",
            is_staff=True,
        )
        Profile.objects.filter(user=self.admin).update(role=Profile.Role.ADMIN)

        self.viewer = User.objects.create_user(
            username="viewer-user",
            email="viewer@example.com",
            password="StrongPass!2345",
            is_staff=True,
        )
        Profile.objects.filter(user=self.viewer).update(role=Profile.Role.VIEWER)

    def test_admin_can_list_panel_users(self):
        self.client.force_authenticate(self.admin)
        response = self.client.get("/auth/users/")
        self.assertEqual(response.status_code, 200)
        usernames = {row["username"] for row in response.data}
        self.assertEqual(usernames, {"admin-user", "viewer-user"})

    def test_viewer_cannot_list_or_create_users(self):
        self.client.force_authenticate(self.viewer)
        self.assertEqual(self.client.get("/auth/users/").status_code, 403)
        response = self.client.post(
            "/auth/users/",
            {
                "username": "new-admin",
                "email": "new@example.com",
                "password": "StrongPass!2345",
                "role": "admin",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_can_create_an_admin_who_can_log_in(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post(
            "/auth/users/",
            {
                "username": "second-admin",
                "email": "second@example.com",
                "first_name": "Second",
                "last_name": "Admin",
                "password": "StrongPass!2345",
                "role": "admin",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["role"], "admin")
        self.assertTrue(response.data["is_staff"])

        created = User.objects.get(username="second-admin")
        self.assertTrue(created.is_staff)
        self.assertTrue(created.check_password("StrongPass!2345"))

        self.client.force_authenticate(None)
        login = self.client.post(
            "/auth/login/",
            {"username": "second-admin", "password": "StrongPass!2345"},
            format="json",
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data["role"], "admin")

    def test_promoting_an_existing_customer_grants_panel_access(self):
        customer = User.objects.create_user(
            username="customer@example.com",
            email="customer@example.com",
            password="unused",
            is_staff=False,
        )
        Profile.objects.filter(user=customer).update(role=Profile.Role.CUSTOMER)

        self.client.force_authenticate(self.admin)
        response = self.client.post(
            "/auth/users/",
            {
                "username": "customer@example.com",
                "email": "customer@example.com",
                "password": "StrongPass!2345",
                "role": "admin",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["id"], customer.pk)
        self.assertEqual(response.data["role"], "admin")

        customer.refresh_from_db()
        self.assertTrue(customer.is_staff)
        self.assertTrue(customer.check_password("StrongPass!2345"))

    def test_admin_can_change_role_and_deactivate_a_user(self):
        self.client.force_authenticate(self.admin)

        promoted = self.client.patch(
            f"/auth/users/{self.viewer.pk}/",
            {"role": "admin"},
            format="json",
        )
        self.assertEqual(promoted.status_code, 200)
        self.assertEqual(promoted.data["role"], "admin")

        deactivated = self.client.patch(
            f"/auth/users/{self.viewer.pk}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(deactivated.status_code, 200)
        self.assertFalse(deactivated.data["is_active"])

    def test_admin_cannot_change_their_own_role(self):
        self.client.force_authenticate(self.admin)
        response = self.client.patch(
            f"/auth/users/{self.admin.pk}/",
            {"role": "viewer"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_password_reset_works(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post(
            f"/auth/users/{self.viewer.pk}/password/",
            {"password": "AnotherStrong!2345"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.check_password("AnotherStrong!2345"))

    def test_weak_password_is_rejected(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post(
            "/auth/users/",
            {
                "username": "weak-admin",
                "email": "weak@example.com",
                "password": "123",
                "role": "admin",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)
