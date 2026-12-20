from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from subscriptions.models import SubscriptionPlan


User = get_user_model()


class StripeCheckoutRedirectUrlTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            email="stripe-client@example.com",
            password="StrongPassword123!",
            role=User.Role.CLIENT,
            is_verified=True,
            is_active=True,
        )
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.GROUP,
            price_monthly="60.00",
            price_yearly="600.00",
            features=["Group Workouts"],
            is_active=True,
        )
        self.api_client = APIClient()
        self.api_client.force_authenticate(user=self.client_user)

    @patch("subscriptions.views.stripe.checkout.Session.create")
    def test_uses_docker_origin_for_stripe_redirect_urls(self, mock_session_create):
        mock_session_create.return_value = SimpleNamespace(
            id="cs_test_docker",
            url="https://checkout.stripe.com/pay/cs_test_docker",
        )

        res = self.api_client.post(
            "/api/subscriptions/client/create-stripe-session/",
            {"plan_id": self.plan.id, "billing_cycle": "MONTHLY"},
            format="json",
            HTTP_ORIGIN="http://localhost",
        )

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        kwargs = mock_session_create.call_args.kwargs
        self.assertTrue(kwargs["success_url"].startswith("http://localhost/client/checkout/success?session_id={CHECKOUT_SESSION_ID}&sub_id="))
        self.assertEqual(kwargs["cancel_url"], "http://localhost/client/checkout/cancel")

    @patch("subscriptions.views.stripe.checkout.Session.create")
    def test_uses_vite_origin_when_origin_is_5173(self, mock_session_create):
        mock_session_create.return_value = SimpleNamespace(
            id="cs_test_vite",
            url="https://checkout.stripe.com/pay/cs_test_vite",
        )

        res = self.api_client.post(
            "/api/subscriptions/client/create-stripe-session/",
            {"plan_id": self.plan.id, "billing_cycle": "MONTHLY"},
            format="json",
            HTTP_ORIGIN="http://localhost:5173",
        )

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        kwargs = mock_session_create.call_args.kwargs
        self.assertTrue(kwargs["success_url"].startswith("http://localhost:5173/client/checkout/success?"))
        self.assertEqual(kwargs["cancel_url"], "http://localhost:5173/client/checkout/cancel")

    @patch("subscriptions.views.stripe.checkout.Session.create")
    def test_uses_referer_origin_when_origin_header_missing(self, mock_session_create):
        mock_session_create.return_value = SimpleNamespace(
            id="cs_test_referer",
            url="https://checkout.stripe.com/pay/cs_test_referer",
        )

        res = self.api_client.post(
            "/api/subscriptions/client/create-stripe-session/",
            {"plan_id": self.plan.id, "billing_cycle": "MONTHLY"},
            format="json",
            HTTP_REFERER="http://localhost/client/plans",
        )

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        kwargs = mock_session_create.call_args.kwargs
        self.assertTrue(kwargs["success_url"].startswith("http://localhost/client/checkout/success?"))

    @patch("subscriptions.views.stripe.checkout.Session.create")
    def test_ignores_untrusted_origin_and_falls_back(self, mock_session_create):
        mock_session_create.return_value = SimpleNamespace(
            id="cs_test_untrusted",
            url="https://checkout.stripe.com/pay/cs_test_untrusted",
        )

        res = self.api_client.post(
            "/api/subscriptions/client/create-stripe-session/",
            {"plan_id": self.plan.id, "billing_cycle": "MONTHLY"},
            format="json",
            HTTP_ORIGIN="https://evil.example.com",
        )

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        kwargs = mock_session_create.call_args.kwargs
        self.assertTrue(kwargs["success_url"].startswith("http://localhost:5173/client/checkout/success?"))
