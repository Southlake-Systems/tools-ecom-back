from rest_framework import status
from rest_framework.test import APITestCase


class ServiceabilityTests(APITestCase):
    def _check(self, pincode, subtotal=None):
        url = f"/shipping/serviceability/?pincode={pincode}"
        if subtotal is not None:
            url += f"&subtotal={subtotal}"
        return self.client.get(url)

    def test_local_kollam_pincode(self):
        response = self._check("691001")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["serviceable"])
        self.assertEqual(response.data["zone"]["name"], "Local delivery — Kollam")

        types = [option["type"] for option in response.data["options"]]
        self.assertEqual(types, ["local_delivery", "courier", "pickup"])

        local = response.data["options"][0]
        self.assertEqual(local["fee"], "50.00")
        self.assertTrue(local["cod_available"])

    def test_kerala_pincode_has_no_local_delivery(self):
        response = self._check("682001")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["zone"]["name"], "Kerala")
        types = [option["type"] for option in response.data["options"]]
        self.assertNotIn("local_delivery", types)
        self.assertIn("courier", types)

    def test_rest_of_india_default_zone(self):
        response = self._check("400001")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["zone"]["name"], "Rest of India")
        courier = next(
            option for option in response.data["options"] if option["type"] == "courier"
        )
        self.assertEqual(courier["fee"], "180.00")

    def test_free_delivery_threshold(self):
        response = self._check("691001", subtotal="2500")
        local = next(
            option
            for option in response.data["options"]
            if option["type"] == "local_delivery"
        )
        self.assertEqual(local["fee"], "0.00")

    def test_invalid_pincode(self):
        response = self._check("123")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
