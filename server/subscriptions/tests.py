from types import SimpleNamespace
from unittest.mock import patch

import stripe
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from client.models import ClientProfile
from payments.models import PaymentTransaction
from subscriptions.models import ClientSubscription, SubscriptionPlan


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
        self.assertTrue(
            kwargs["success_url"].startswith(
                "http://localhost/client/checkout/success?session_id={CHECKOUT_SESSION_ID}&sub_id="
            )
        )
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
        self.assertTrue(
            kwargs["success_url"].startswith(
                "http://localhost:5173/client/checkout/success?"
            )
        )
        self.assertEqual(
            kwargs["cancel_url"], "http://localhost:5173/client/checkout/cancel"
        )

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
        self.assertTrue(
            kwargs["success_url"].startswith(
                "http://localhost/client/checkout/success?"
            )
        )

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
        self.assertTrue(
            kwargs["success_url"].startswith(
                "http://localhost:5173/client/checkout/success?"
            )
        )


class StripeSessionVerificationTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            email="stripe-verify@example.com",
            password="StrongPassword123!",
            role=User.Role.CLIENT,
            is_verified=True,
            is_active=True,
        )
        ClientProfile.objects.create(
            user=self.client_user,
            first_name="Verify",
            last_name="Client",
        )
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.PREMIUM,
            price_monthly="84.00",
            price_yearly="840.00",
            features=["Personal Training"],
            is_active=True,
        )
        self.subscription = ClientSubscription.objects.create(
            client=self.client_user,
            plan=self.plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.PENDING,
            amount_paid="84.00",
            currency="USD",
            stripe_session_id="cs_live_paid_123",
        )
        self.confirm_url = reverse(
            "client-confirm", kwargs={"subscription_id": self.subscription.id}
        )
        self.api_client = APIClient()
        self.api_client.force_authenticate(user=self.client_user)

    @override_settings(DEBUG=False)
    def test_simulated_confirm_without_any_stripe_session_blocked_in_production(self):
        non_stripe_sub = ClientSubscription.objects.create(
            client=self.client_user,
            plan=self.plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.PENDING,
            amount_paid="84.00",
            currency="USD",
            stripe_session_id=None,
        )
        url = reverse("client-confirm", kwargs={"subscription_id": non_stripe_sub.id})
        res = self.api_client.post(url, {}, format="json")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        non_stripe_sub.refresh_from_db()
        self.assertEqual(
            non_stripe_sub.payment_status, ClientSubscription.PaymentStatus.PENDING
        )

    @override_settings(DEBUG=False)
    @patch("subscriptions.services.stripe.checkout.Session.retrieve")
    def test_production_confirm_without_body_verifies_stored_stripe_session(self, mock_retrieve):
        mock_retrieve.return_value = stripe.checkout.Session.construct_from(
            {
                "id": "cs_live_paid_123",
                "object": "checkout.session",
                "payment_status": "paid",
                "payment_intent": "pi_live_123",
                "currency": "usd",
                "client_reference_id": str(self.subscription.id),
                "metadata": {"subscription_id": str(self.subscription.id)},
            },
            "sk_test_dummy",
        )

        res = self.api_client.post(self.confirm_url, {}, format="json")

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        mock_retrieve.assert_called_once_with("cs_live_paid_123")
        self.subscription.refresh_from_db()
        self.assertEqual(
            self.subscription.payment_status, ClientSubscription.PaymentStatus.ACTIVE
        )
        tx = PaymentTransaction.objects.get(subscription=self.subscription)
        self.assertEqual(tx.status, PaymentTransaction.Status.SUCCESS)
        self.assertEqual(tx.raw_response.get("id"), "cs_live_paid_123")

    @override_settings(DEBUG=False)
    @patch("subscriptions.services.stripe.checkout.Session.retrieve")
    def test_production_confirm_verifies_paid_stripe_session_idempotently(self, mock_retrieve):
        mock_retrieve.return_value = stripe.checkout.Session.construct_from(
            {
                "id": "cs_live_paid_123",
                "object": "checkout.session",
                "payment_status": "paid",
                "payment_intent": None,
                "currency": "usd",
                "client_reference_id": str(self.subscription.id),
                "metadata": {"subscription_id": str(self.subscription.id)},
            },
            "sk_test_dummy",
        )

        res = self.api_client.post(
            self.confirm_url,
            {"session_id": "cs_live_paid_123"},
            format="json",
        )

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.subscription.refresh_from_db()
        self.assertEqual(
            self.subscription.payment_status, ClientSubscription.PaymentStatus.ACTIVE
        )
        self.assertEqual(
            PaymentTransaction.objects.filter(subscription=self.subscription).count(),
            1,
        )

        # Calling confirm again after webhook/prior activation stays idempotent
        second_res = self.api_client.post(
            self.confirm_url,
            {"session_id": "cs_live_paid_123"},
            format="json",
        )
        self.assertEqual(second_res.status_code, status.HTTP_200_OK)
        self.assertEqual(
            PaymentTransaction.objects.filter(subscription=self.subscription).count(),
            1,
        )

    @override_settings(DEBUG=False)
    @patch("subscriptions.services.stripe.checkout.Session.retrieve")
    def test_production_confirm_rejects_unpaid_or_mismatched_session(self, mock_retrieve):
        mock_retrieve.return_value = {
            "id": "cs_live_paid_123",
            "payment_status": "unpaid",
            "client_reference_id": str(self.subscription.id),
            "metadata": {"subscription_id": str(self.subscription.id)},
        }

        # Both empty body (using stored session) and explicit session reject unpaid sessions
        unpaid_empty_res = self.api_client.post(self.confirm_url, {}, format="json")
        self.assertEqual(unpaid_empty_res.status_code, status.HTTP_400_BAD_REQUEST)

        unpaid_res = self.api_client.post(
            self.confirm_url,
            {"session_id": "cs_live_paid_123"},
            format="json",
        )
        self.assertEqual(unpaid_res.status_code, status.HTTP_400_BAD_REQUEST)

        mismatch_res = self.api_client.post(
            self.confirm_url,
            {"session_id": "cs_other_999"},
            format="json",
        )
        self.assertEqual(mismatch_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.subscription.refresh_from_db()
        self.assertEqual(
            self.subscription.payment_status, ClientSubscription.PaymentStatus.PENDING
        )

    @override_settings(DEBUG=False)
    @patch("subscriptions.services.stripe.checkout.Session.retrieve")
    def test_production_confirm_rejects_invalid_stripe_session_error(self, mock_retrieve):
        mock_retrieve.side_effect = stripe.error.InvalidRequestError(
            "No such checkout.session", param="id"
        )

        res = self.api_client.post(self.confirm_url, {}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.subscription.refresh_from_db()
        self.assertEqual(
            self.subscription.payment_status, ClientSubscription.PaymentStatus.PENDING
        )

    @patch("subscriptions.views.stripe.Webhook.construct_event")
    def test_webhook_checkout_completed_handles_stripe_object(self, mock_construct_event):
        mock_construct_event.return_value = stripe.Event.construct_from(
            {
                "id": "evt_live_123",
                "object": "event",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_live_paid_123",
                        "object": "checkout.session",
                        "payment_status": "paid",
                        "payment_intent": "pi_webhook_123",
                        "currency": "usd",
                        "metadata": {"subscription_id": str(self.subscription.id)},
                    }
                },
            },
            "sk_test_dummy",
        )

        webhook_client = APIClient()
        res = webhook_client.post(
            reverse("stripe-webhook"),
            data=b"{}",
            content_type="application/json",
            HTTP_STRIPE_SIGNATURE="t=1,v1=sig",
        )

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.subscription.refresh_from_db()
        self.assertEqual(
            self.subscription.payment_status, ClientSubscription.PaymentStatus.ACTIVE
        )
        tx = PaymentTransaction.objects.get(subscription=self.subscription)
        self.assertEqual(tx.stripe_payment_intent_id, "pi_webhook_123")
        self.assertEqual(tx.raw_response.get("id"), "cs_live_paid_123")
