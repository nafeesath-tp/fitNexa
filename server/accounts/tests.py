from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from fitNexa.asgi import OriginValidator


class ProductionCsrfAndSecurityTests(TestCase):
    def setUp(self):
        self.csrf_client = APIClient(enforce_csrf_checks=True)

    def test_signup_requires_csrf_token_and_succeeds_with_api_csrf_cookie(self):
        signup_url = reverse("signup")
        payload = {
            "email": "csrf-client@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
            "role": "CLIENT",
        }

        with patch("accounts.services.send_otp_email"):
            rejected = self.csrf_client.post(
                signup_url,
                payload,
                format="json",
                HTTP_ORIGIN="https://www.fitnexa.live",
                HTTP_X_FORWARDED_PROTO="https",
            )
        self.assertEqual(rejected.status_code, status.HTTP_403_FORBIDDEN)

        csrf_res = self.csrf_client.get(reverse("csrf-token"))
        self.assertEqual(csrf_res.status_code, status.HTTP_200_OK)
        token = csrf_res.json()["csrfToken"]

        with patch("accounts.services.send_otp_email"):
            accepted = self.csrf_client.post(
                signup_url,
                payload,
                format="json",
                HTTP_X_CSRFTOKEN=token,
                HTTP_ORIGIN="https://www.fitnexa.live",
                HTTP_X_FORWARDED_PROTO="https",
            )

        self.assertEqual(accepted.status_code, status.HTTP_201_CREATED)

    @override_settings(DEBUG=False)
    def test_websocket_origin_validator_allows_production_frontend_origin(self):
        async def dummy_app(scope, receive, send):
            return None

        from django.conf import settings
        validator = OriginValidator(
            dummy_app,
            list(settings.CORS_ALLOWED_ORIGINS) + ["https://api.fitnexa.live"],
        )
        from urllib.parse import urlparse
        self.assertTrue(validator.valid_origin(urlparse("https://www.fitnexa.live")))
        self.assertTrue(validator.valid_origin(urlparse("https://fitnexa.live")))
        self.assertFalse(validator.valid_origin(urlparse("https://evil.example.com")))
