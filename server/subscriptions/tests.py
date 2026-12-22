from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import stripe
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from client.models import ClientProfile
from notifications.models import Notification
from payments.models import PaymentTransaction, SubscriptionCreditLedger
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


class AdminPlanDiscountTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            email="admin-plans@example.com",
            password="StrongPassword123!",
            role=User.Role.ADMIN,
            is_verified=True,
            is_active=True,
        )
        self.api_client = APIClient()
        self.api_client.force_authenticate(user=self.admin_user)
        self.list_url = reverse("admin-plan-list-create")

    def test_create_plan_auto_calculates_yearly_price_from_discount(self):
        res = self.api_client.post(
            self.list_url,
            {
                "name": "PREMIUM",
                "price_monthly": "84.00",
                "yearly_discount_percent": "16.67",
                "features": ["Personal training", "AI workout and diet plans"],
                "is_active": True,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        data = res.data["data"]
        self.assertEqual(Decimal(data["price_monthly"]), Decimal("84.00"))
        self.assertEqual(Decimal(data["yearly_discount_percent"]), Decimal("16.67"))
        self.assertEqual(Decimal(data["regular_yearly_price"]), Decimal("1008.00"))
        self.assertEqual(Decimal(data["price_yearly"]), Decimal("839.97"))
        self.assertEqual(Decimal(data["yearly_savings_amount"]), Decimal("168.03"))

    def test_update_plan_recalculates_yearly_price_and_rejects_invalid_values(self):
        plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.GROUP,
            price_monthly=Decimal("60.00"),
            yearly_discount_percent=Decimal("16.67"),
            price_yearly=Decimal("599.98"),
            features=["Group workouts"],
            is_active=True,
        )
        detail_url = reverse("admin-plan-detail", kwargs={"plan_id": plan.id})

        update_res = self.api_client.patch(
            detail_url,
            {"price_monthly": "50.00", "yearly_discount_percent": "20.00"},
            format="json",
        )
        self.assertEqual(update_res.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(update_res.data["data"]["price_yearly"]), Decimal("480.00"))

        neg_price_res = self.api_client.patch(
            detail_url,
            {"price_monthly": "-10.00"},
            format="json",
        )
        self.assertEqual(neg_price_res.status_code, status.HTTP_400_BAD_REQUEST)

        low_disc_res = self.api_client.patch(
            detail_url,
            {"yearly_discount_percent": "-5.00"},
            format="json",
        )
        self.assertEqual(low_disc_res.status_code, status.HTTP_400_BAD_REQUEST)

        high_disc_res = self.api_client.patch(
            detail_url,
            {"yearly_discount_percent": "120.00"},
            format="json",
        )
        self.assertEqual(high_disc_res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_can_permanently_delete_deactivated_unused_plan_only(self):
        plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.GROUP,
            price_monthly=Decimal("60.00"),
            yearly_discount_percent=Decimal("16.67"),
            price_yearly=Decimal("600.00"),
            features=["Group workouts"],
            is_active=True,
        )
        detail_url = reverse("admin-plan-detail", kwargs={"plan_id": plan.id})

        # Active plan cannot be permanently deleted until deactivated
        active_del_res = self.api_client.delete(f"{detail_url}?permanent=true")
        self.assertEqual(active_del_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(SubscriptionPlan.objects.filter(id=plan.id).exists())

        # Deactivate first, then permanently delete succeeds when no subscriptions exist
        deact_res = self.api_client.delete(detail_url)
        self.assertEqual(deact_res.status_code, status.HTTP_200_OK)
        perm_res = self.api_client.delete(f"{detail_url}?permanent=true")
        self.assertEqual(perm_res.status_code, status.HTTP_200_OK)
        self.assertFalse(SubscriptionPlan.objects.filter(id=plan.id).exists())

        # Deactivated plan with existing ClientSubscription history returns 400 safely
        linked_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.PREMIUM,
            price_monthly=Decimal("84.00"),
            yearly_discount_percent=Decimal("16.67"),
            price_yearly=Decimal("840.00"),
            features=["PT"],
            is_active=False,
        )
        client_user = User.objects.create_user(
            email="linked-client@example.com",
            password="StrongPassword123!",
            role=User.Role.CLIENT,
            is_verified=True,
            is_active=True,
        )
        ClientSubscription.objects.create(
            client=client_user,
            plan=linked_plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.ACTIVE,
            amount_paid=Decimal("84.00"),
        )
        linked_url = reverse("admin-plan-detail", kwargs={"plan_id": linked_plan.id})
        blocked_res = self.api_client.delete(f"{linked_url}?permanent=true")
        self.assertEqual(blocked_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(SubscriptionPlan.objects.filter(id=linked_plan.id).exists())


class RecurringCheckoutSessionTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            email="recurring-client@example.com",
            password="StrongPassword123!",
            role=User.Role.CLIENT,
            is_verified=True,
            is_active=True,
        )
        ClientProfile.objects.create(
            user=self.client_user,
            first_name="Recurring",
            last_name="Client",
        )
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.PREMIUM,
            price_monthly=Decimal("84.00"),
            yearly_discount_percent=Decimal("16.67"),
            price_yearly=Decimal("840.00"),
            features=["Personal Training", "AI Plans"],
            is_active=True,
        )
        self.api_client = APIClient()
        self.api_client.force_authenticate(user=self.client_user)

    @patch("subscriptions.views.stripe.checkout.Session.create")
    def test_monthly_and_yearly_sessions_use_subscription_mode_and_recurring_intervals(
        self, mock_session_create
    ):
        mock_session_create.return_value = SimpleNamespace(
            id="cs_sub_monthly_1",
            url="https://checkout.stripe.com/pay/cs_sub_monthly_1",
        )

        res_monthly = self.api_client.post(
            reverse("client-purchase"),
            {"plan_id": self.plan.id, "billing_cycle": "MONTHLY"},
            format="json",
        )
        self.assertEqual(res_monthly.status_code, status.HTTP_200_OK)
        m_kwargs = mock_session_create.call_args.kwargs
        self.assertEqual(m_kwargs["mode"], "subscription")
        self.assertNotIn("payment_intent_data", m_kwargs)
        self.assertEqual(m_kwargs["line_items"][0]["price_data"]["unit_amount"], 8400)
        self.assertEqual(
            m_kwargs["line_items"][0]["price_data"]["recurring"],
            {"interval": "month"},
        )
        self.assertIn("subscription_data", m_kwargs)

        mock_session_create.return_value = SimpleNamespace(
            id="cs_sub_yearly_1",
            url="https://checkout.stripe.com/pay/cs_sub_yearly_1",
        )
        res_yearly = self.api_client.post(
            reverse("client-purchase"),
            {"plan_id": self.plan.id, "billing_cycle": "YEARLY"},
            format="json",
        )
        self.assertEqual(res_yearly.status_code, status.HTTP_200_OK)
        y_kwargs = mock_session_create.call_args.kwargs
        self.assertEqual(y_kwargs["mode"], "subscription")
        self.assertEqual(y_kwargs["line_items"][0]["price_data"]["unit_amount"], 84000)
        self.assertEqual(
            y_kwargs["line_items"][0]["price_data"]["recurring"],
            {"interval": "year"},
        )


class AutoRenewalCancellationTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            email="cancel-client@example.com",
            password="StrongPassword123!",
            role=User.Role.CLIENT,
            is_verified=True,
            is_active=True,
        )
        ClientProfile.objects.create(
            user=self.client_user,
            first_name="Cancel",
            last_name="Client",
        )
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.PREMIUM,
            price_monthly=Decimal("84.00"),
            yearly_discount_percent=Decimal("16.67"),
            price_yearly=Decimal("840.00"),
            features=["Personal Training"],
            is_active=True,
        )
        self.now = timezone.now()
        self.expires_at = self.now + timedelta(days=30)
        self.subscription = ClientSubscription.objects.create(
            client=self.client_user,
            plan=self.plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.ACTIVE,
            auto_renew=True,
            cancel_at_period_end=False,
            amount_paid=Decimal("84.00"),
            currency="USD",
            stripe_subscription_id="sub_live_cancel_123",
            stripe_customer_id="cus_live_cancel_123",
            started_at=self.now,
            cycle_started_at=self.now,
            expires_at=self.expires_at,
        )
        self.api_client = APIClient()
        self.api_client.force_authenticate(user=self.client_user)

    @patch("subscriptions.services.stripe.Subscription.modify")
    def test_client_turns_off_auto_renewal_while_retaining_active_access(self, mock_modify):
        period_end_ts = int(self.expires_at.timestamp())
        mock_modify.return_value = stripe.Subscription.construct_from(
            {
                "id": "sub_live_cancel_123",
                "object": "subscription",
                "status": "active",
                "cancel_at_period_end": True,
                "current_period_end": period_end_ts,
            },
            "sk_test_dummy",
        )

        url = reverse("client-cancel-auto-renew", kwargs={"subscription_id": self.subscription.id})
        res = self.api_client.post(url, {}, format="json")

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        mock_modify.assert_called_once_with("sub_live_cancel_123", cancel_at_period_end=True)

        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.payment_status, ClientSubscription.PaymentStatus.ACTIVE)
        self.assertFalse(self.subscription.auto_renew)
        self.assertTrue(self.subscription.cancel_at_period_end)
        self.assertIsNotNone(self.subscription.canceled_at)
        self.assertTrue(self.subscription.is_currently_active)
        self.assertEqual(res.data["data"]["status_label"], "Active until expiry")

        # Client still has active access via /current/ and /me/
        cur_res = self.api_client.get(reverse("client-current"))
        self.assertEqual(cur_res.status_code, status.HTTP_200_OK)
        self.assertEqual(cur_res.data["data"]["payment_status"], "ACTIVE")
        self.assertTrue(cur_res.data["data"]["cancel_at_period_end"])

        # Repeated cancellation stays idempotent without extra Stripe API call
        second_res = self.api_client.post(url, {}, format="json")
        self.assertEqual(second_res.status_code, status.HTTP_200_OK)
        mock_modify.assert_called_once()

        # Client can turn auto-renewal back ON before expiry
        mock_modify.return_value = stripe.Subscription.construct_from(
            {
                "id": "sub_live_cancel_123",
                "object": "subscription",
                "status": "active",
                "cancel_at_period_end": False,
                "current_period_end": period_end_ts,
            },
            "sk_test_dummy",
        )
        resume_url = reverse("client-resume-auto-renew", kwargs={"subscription_id": self.subscription.id})
        resume_res = self.api_client.post(resume_url, {}, format="json")
        self.assertEqual(resume_res.status_code, status.HTTP_200_OK)
        mock_modify.assert_called_with("sub_live_cancel_123", cancel_at_period_end=False)
        self.subscription.refresh_from_db()
        self.assertTrue(self.subscription.auto_renew)
        self.assertFalse(self.subscription.cancel_at_period_end)
        self.assertIsNone(self.subscription.canceled_at)
        self.assertEqual(resume_res.data["data"]["status_label"], "Active")

    @patch("subscriptions.services.stripe.Subscription.cancel")
    @patch("subscriptions.services.stripe.Subscription.modify")
    @patch("subscriptions.services.stripe.Subscription.retrieve")
    def test_checkout_defaults_auto_renew_on_and_respects_initial_off_choice(
        self, mock_retrieve, mock_modify, mock_cancel
    ):
        from subscriptions.services import purchase_subscription, handle_successful_payment

        period_end_ts = int((timezone.now() + timedelta(days=30)).timestamp())
        mock_retrieve.return_value = stripe.Subscription.construct_from(
            {
                "id": "sub_init_choice_1",
                "object": "subscription",
                "status": "active",
                "cancel_at_period_end": False,
                "current_period_end": period_end_ts,
            },
            "sk_test_dummy",
        )
        mock_modify.return_value = stripe.Subscription.construct_from(
            {
                "id": "sub_init_choice_1",
                "object": "subscription",
                "status": "active",
                "cancel_at_period_end": True,
                "current_period_end": period_end_ts,
            },
            "sk_test_dummy",
        )

        group_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.GROUP,
            price_monthly=Decimal("60.00"),
            yearly_discount_percent=Decimal("16.67"),
            price_yearly=Decimal("600.00"),
            features=["Group training"],
            is_active=True,
        )
        sub = purchase_subscription(
            self.client_user,
            plan_id=group_plan.id,
            billing_cycle=ClientSubscription.BillingCycle.YEARLY,
            auto_renew=False,
        )
        self.assertFalse(sub.auto_renew)

        handle_successful_payment(
            sub.id,
            stripe_session={
                "id": "cs_init_off_1",
                "payment_status": "paid",
                "subscription": "sub_init_choice_1",
                "customer": "cus_init_choice_1",
                "currency": "usd",
            },
        )
        mock_modify.assert_called_once_with("sub_init_choice_1", cancel_at_period_end=True)
        sub.refresh_from_db()
        self.assertEqual(sub.payment_status, ClientSubscription.PaymentStatus.ACTIVE)
        self.assertFalse(sub.auto_renew)
        self.assertTrue(sub.cancel_at_period_end)

    @patch("subscriptions.services.stripe.checkout.Session.retrieve")
    @patch("subscriptions.services.stripe.Subscription.modify")
    def test_cancel_recovers_stripe_sub_id_from_session_when_missing(
        self, mock_modify, mock_session_retrieve
    ):
        legacy_or_unsynced = ClientSubscription.objects.create(
            client=self.client_user,
            plan=self.plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.ACTIVE,
            auto_renew=True,
            cancel_at_period_end=False,
            amount_paid=Decimal("84.00"),
            currency="USD",
            stripe_session_id="cs_recover_123",
            stripe_subscription_id=None,
            started_at=self.now,
            cycle_started_at=self.now,
            expires_at=self.expires_at,
        )
        mock_session_retrieve.return_value = stripe.checkout.Session.construct_from(
            {
                "id": "cs_recover_123",
                "object": "checkout.session",
                "subscription": "sub_recovered_123",
                "customer": "cus_recovered_123",
            },
            "sk_test_dummy",
        )
        mock_modify.return_value = stripe.Subscription.construct_from(
            {
                "id": "sub_recovered_123",
                "object": "subscription",
                "status": "active",
                "cancel_at_period_end": True,
                "current_period_end": int(self.expires_at.timestamp()),
            },
            "sk_test_dummy",
        )

        url = reverse("client-cancel-auto-renew", kwargs={"subscription_id": legacy_or_unsynced.id})
        res = self.api_client.post(url, {}, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        mock_modify.assert_called_once_with("sub_recovered_123", cancel_at_period_end=True)
        legacy_or_unsynced.refresh_from_db()
        self.assertEqual(legacy_or_unsynced.stripe_subscription_id, "sub_recovered_123")
        self.assertFalse(legacy_or_unsynced.auto_renew)
        self.assertTrue(legacy_or_unsynced.cancel_at_period_end)


class RecurringWebhookLifecycleTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            email="webhook-client@example.com",
            password="StrongPassword123!",
            role=User.Role.CLIENT,
            is_verified=True,
            is_active=True,
        )
        self.profile = ClientProfile.objects.create(
            user=self.client_user,
            first_name="Webhook",
            last_name="Client",
        )
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.PREMIUM,
            price_monthly=Decimal("84.00"),
            yearly_discount_percent=Decimal("16.67"),
            price_yearly=Decimal("840.00"),
            features=["Personal Training"],
            is_active=True,
        )
        self.subscription = ClientSubscription.objects.create(
            client=self.client_user,
            plan=self.plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.PENDING,
            auto_renew=True,
            amount_paid=Decimal("84.00"),
            currency="USD",
            stripe_session_id="cs_sub_hook_1",
        )
        self.webhook_url = reverse("stripe-webhook")
        self.webhook_client = APIClient()

    def _post_event(self, event_payload):
        with patch("subscriptions.views.stripe.Webhook.construct_event") as mock_construct:
            mock_construct.return_value = stripe.Event.construct_from(event_payload, "sk_test_dummy")
            return self.webhook_client.post(
                self.webhook_url,
                data=b"{}",
                content_type="application/json",
                HTTP_STRIPE_SIGNATURE="t=1,v1=sig",
            )

    @patch("subscriptions.services.stripe.Subscription.retrieve")
    def test_checkout_renewal_failure_sync_and_deletion_lifecycle(self, mock_sub_retrieve):
        first_end = int((timezone.now() + timedelta(days=30)).timestamp())
        second_end = int((timezone.now() + timedelta(days=60)).timestamp())

        mock_sub_retrieve.return_value = stripe.Subscription.construct_from(
            {
                "id": "sub_hook_123",
                "object": "subscription",
                "status": "active",
                "customer": "cus_hook_123",
                "cancel_at_period_end": False,
                "current_period_end": first_end,
            },
            "sk_test_dummy",
        )

        # 1. checkout.session.completed activates initial subscription
        res_checkout = self._post_event({
            "id": "evt_1",
            "object": "event",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_sub_hook_1",
                    "object": "checkout.session",
                    "mode": "subscription",
                    "payment_status": "paid",
                    "subscription": "sub_hook_123",
                    "customer": "cus_hook_123",
                    "currency": "usd",
                    "metadata": {"subscription_id": str(self.subscription.id)},
                }
            },
        })
        self.assertEqual(res_checkout.status_code, status.HTTP_200_OK)
        self.subscription.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.subscription.payment_status, ClientSubscription.PaymentStatus.ACTIVE)
        self.assertEqual(self.subscription.stripe_subscription_id, "sub_hook_123")
        self.assertEqual(self.subscription.stripe_customer_id, "cus_hook_123")
        self.assertTrue(self.subscription.auto_renew)
        self.assertEqual(self.profile.session_credits, 12)

        # 2. Initial invoice.paid (subscription_create) must NOT duplicate payment or credits
        res_init_inv = self._post_event({
            "id": "evt_2",
            "object": "event",
            "type": "invoice.paid",
            "data": {
                "object": {
                    "id": "in_init_1",
                    "object": "invoice",
                    "billing_reason": "subscription_create",
                    "subscription": "sub_hook_123",
                    "amount_paid": 8400,
                    "currency": "usd",
                    "lines": {"data": [{"period": {"end": first_end}}]},
                }
            },
        })
        self.assertEqual(res_init_inv.status_code, status.HTTP_200_OK)
        self.assertEqual(PaymentTransaction.objects.filter(subscription=self.subscription).count(), 1)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.session_credits, 12)

        # 3. Renewal invoice.paid (subscription_cycle) extends access, expires unused credits, and grants fresh 12 credits idempotently
        renewal_event = {
            "id": "evt_3",
            "object": "event",
            "type": "invoice.paid",
            "data": {
                "object": {
                    "id": "in_cycle_2",
                    "object": "invoice",
                    "billing_reason": "subscription_cycle",
                    "subscription": "sub_hook_123",
                    "amount_paid": 8400,
                    "currency": "usd",
                    "lines": {"data": [{"period": {"end": second_end}}]},
                }
            },
        }
        res_renew = self._post_event(renewal_event)
        res_renew_dup = self._post_event(renewal_event)
        self.assertEqual(res_renew.status_code, status.HTTP_200_OK)
        self.assertEqual(res_renew_dup.status_code, status.HTTP_200_OK)

        self.subscription.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.subscription.renewal_count, 1)
        self.assertGreater(self.subscription.expires_at.timestamp(), first_end)
        self.assertEqual(self.profile.session_credits, 12)
        self.assertEqual(
            PaymentTransaction.objects.filter(
                subscription=self.subscription,
                transaction_type=PaymentTransaction.TransactionType.SUBSCRIPTION_RENEWAL,
            ).count(),
            1,
        )
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.client_user,
                notification_type=Notification.NotificationType.SUBSCRIPTION_RENEWED,
            ).count(),
            1,
        )

        # 4. customer.subscription.updated syncs cancel_at_period_end while keeping ACTIVE
        res_sync = self._post_event({
            "id": "evt_4",
            "object": "event",
            "type": "customer.subscription.updated",
            "data": {
                "object": {
                    "id": "sub_hook_123",
                    "object": "subscription",
                    "status": "active",
                    "cancel_at_period_end": True,
                    "current_period_end": second_end,
                }
            },
        })
        self.assertEqual(res_sync.status_code, status.HTTP_200_OK)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.payment_status, ClientSubscription.PaymentStatus.ACTIVE)
        self.assertTrue(self.subscription.cancel_at_period_end)
        self.assertFalse(self.subscription.auto_renew)

        # 5. invoice.payment_failed records failure and notifies client once
        fail_event = {
            "id": "evt_5",
            "object": "event",
            "type": "invoice.payment_failed",
            "data": {
                "object": {
                    "id": "in_fail_3",
                    "object": "invoice",
                    "subscription": "sub_hook_123",
                    "last_finalization_error": {"message": "Card declined"},
                }
            },
        }
        self._post_event(fail_event)
        self._post_event(fail_event)
        self.assertEqual(
            PaymentTransaction.objects.filter(
                subscription=self.subscription,
                status=PaymentTransaction.Status.FAILED,
            ).count(),
            1,
        )
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.client_user,
                notification_type=Notification.NotificationType.SUBSCRIPTION_PAYMENT_FAILED,
            ).count(),
            1,
        )

        # 6. customer.subscription.deleted marks ended (EXPIRED) and expires unused credits
        res_deleted = self._post_event({
            "id": "evt_6",
            "object": "event",
            "type": "customer.subscription.deleted",
            "data": {
                "object": {
                    "id": "sub_hook_123",
                    "object": "subscription",
                    "status": "canceled",
                    "cancel_at_period_end": True,
                }
            },
        })
        self.assertEqual(res_deleted.status_code, status.HTTP_200_OK)
        self.subscription.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.subscription.payment_status, ClientSubscription.PaymentStatus.EXPIRED)
        self.assertFalse(self.subscription.auto_renew)
        self.assertEqual(self.profile.session_credits, 0)
        self.assertTrue(
            SubscriptionCreditLedger.objects.filter(
                subscription=self.subscription,
                action=SubscriptionCreditLedger.Action.EXPIRED,
            ).exists()
        )
