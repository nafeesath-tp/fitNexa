"""
Subscription Service Layer
==========================
All business logic lives here — views stay thin.

Payment integration:
  Stripe Checkout Session is initiated via `create-stripe-session`,
  and confirmed via Stripe webhook calling `handle_successful_payment`.
  A simulated confirm endpoint (`confirm_subscription_payment`) is also available for testing.
"""

from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timedelta, timezone as dt_timezone
import logging

import stripe
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from .models import SubscriptionPlan, ClientSubscription

logger = logging.getLogger(__name__)


# ── Helpers ───────────────────────────────────────────────────────────────────

def calculate_yearly_price(
    price_monthly: Decimal,
    yearly_discount_percent: Decimal = Decimal("0.00"),
) -> Decimal:
    """Calculate discounted annual price from monthly price and discount percentage."""
    monthly = Decimal(str(price_monthly or 0))
    discount = Decimal(str(yearly_discount_percent or 0))
    regular_annual = (monthly * Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    yearly = (
        regular_annual * (Decimal("100.00") - discount) / Decimal("100.00")
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return max(yearly, Decimal("0.00"))


def infer_yearly_discount_percent(
    price_monthly: Decimal,
    price_yearly: Decimal,
) -> Decimal:
    """Infer yearly discount % when only monthly and yearly prices are supplied."""
    monthly = Decimal(str(price_monthly or 0))
    yearly = Decimal(str(price_yearly or 0))
    if monthly <= Decimal("0.00"):
        return Decimal("0.00")
    regular_annual = monthly * Decimal("12")
    if yearly >= regular_annual:
        return Decimal("0.00")
    pct = ((regular_annual - yearly) / regular_annual * Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return min(Decimal("100.00"), max(Decimal("0.00"), pct))


def _timestamp_to_aware_dt(ts):
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(int(ts), tz=dt_timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


def _extract_stripe_id(val) -> str:
    if not val:
        return ""
    if isinstance(val, dict):
        return str(val.get("id") or "")
    return str(val)


def _extract_subscription_period_end(sub_data: dict):
    if not sub_data:
        return None
    ts = sub_data.get("current_period_end")
    if not ts:
        items = (sub_data.get("items") or {}).get("data") or []
        if items and isinstance(items[0], dict):
            ts = items[0].get("current_period_end")
    return _timestamp_to_aware_dt(ts)


def _extract_invoice_period_end(invoice_data: dict):
    lines = (invoice_data.get("lines") or {}).get("data") or []
    for line in reversed(lines):
        if isinstance(line, dict):
            end_ts = (line.get("period") or {}).get("end")
            if end_ts:
                return _timestamp_to_aware_dt(end_ts)
    return _timestamp_to_aware_dt(invoice_data.get("period_end"))


def _retrieve_stripe_subscription(stripe_sub_id: str) -> dict:
    if not stripe_sub_id:
        return {}
    try:
        stripe.api_key = settings.STRIPE_SECRET_KEY
        return stripe_object_to_dict(stripe.Subscription.retrieve(stripe_sub_id))
    except Exception as exc:
        logger.debug("Could not retrieve Stripe subscription %s: %s", stripe_sub_id, exc)
        return {}


def _calculate_amount(plan: SubscriptionPlan, billing_cycle: str) -> Decimal:
    """Return the correct recurring price for the chosen billing cycle."""
    if billing_cycle == ClientSubscription.BillingCycle.YEARLY:
        return plan.price_yearly
    return plan.price_monthly


def _calculate_expiry(billing_cycle: str, from_dt=None):
    """Fallback expiry calculation (28 days monthly, 364 days yearly) when Stripe period_end isn't present."""
    now = from_dt or timezone.now()
    if billing_cycle == ClientSubscription.BillingCycle.YEARLY:
        return now + timedelta(days=364)
    return now + timedelta(days=28)


def _cancel_old_active_subscriptions(client, exclude_id: int, keep_stripe_sub_id: str = ""):
    """Cancel previous active DB subscriptions and their old Stripe recurring schedules."""
    old_subs = list(
        ClientSubscription.objects.filter(
            client=client,
            payment_status=ClientSubscription.PaymentStatus.ACTIVE,
        ).exclude(id=exclude_id)
    )
    if not old_subs:
        return

    now = timezone.now()
    for old_sub in old_subs:
        old_stripe_id = (old_sub.stripe_subscription_id or "").strip()
        if old_stripe_id and old_stripe_id != keep_stripe_sub_id:
            try:
                stripe.api_key = settings.STRIPE_SECRET_KEY
                stripe.Subscription.cancel(old_stripe_id)
            except Exception as exc:
                logger.warning("Failed cancelling superseded Stripe subscription %s: %s", old_stripe_id, exc)

    ClientSubscription.objects.filter(id__in=[s.id for s in old_subs]).update(
        payment_status=ClientSubscription.PaymentStatus.CANCELLED,
        auto_renew=False,
        canceled_at=now,
    )


def _activate_subscription(
    subscription: ClientSubscription,
    *,
    expires_at=None,
    started_at=None,
) -> ClientSubscription:
    """
    Move a subscription from PENDING → ACTIVE.
    Sets started_at, cycle_started_at, and expires_at.
    Allocates initial 28-day period credits (12 PT or 16 Group) via payments service.
    """
    now = started_at or timezone.now()
    subscription.payment_status = ClientSubscription.PaymentStatus.ACTIVE
    subscription.started_at     = now
    subscription.cycle_started_at = now
    subscription.expires_at     = expires_at or _calculate_expiry(subscription.billing_cycle, from_dt=now)
    subscription.save(
        update_fields=[
            "payment_status",
            "started_at",
            "cycle_started_at",
            "expires_at",
            "updated_at",
        ]
    )

    # Allocate initial period credits atomically with idempotency protection
    from payments.services import allocate_subscription_credits
    allocate_subscription_credits(subscription, period_number=1)

    from notifications.models import Notification
    from notifications.services import create_notification, notify_admins
    create_notification(
        recipient=subscription.client,
        notification_type=Notification.NotificationType.SUBSCRIPTION_ACTIVATED,
        related_object_id=subscription.id,
    )
    notify_admins(
        Notification.NotificationType.SUBSCRIPTION_PURCHASED,
        related_object_id=subscription.id,
    )

    return subscription


# ── Public ────────────────────────────────────────────────────────────────────

def get_active_plans() -> list:
    """Return all active subscription plans ordered by price."""
    return SubscriptionPlan.objects.filter(is_active=True).order_by("price_monthly")


# ── Admin ─────────────────────────────────────────────────────────────────────

def create_plan(validated_data: dict) -> SubscriptionPlan:
    """Create a new subscription plan."""

    name = validated_data["name"]
    is_active = validated_data.get("is_active", True)

    # Prevent duplicate ACTIVE plans only
    if is_active and SubscriptionPlan.objects.filter(
        name=name,
        is_active=True
    ).exists():
        raise serializers.ValidationError({
            "name": f"An active {name} plan already exists."
        })

    return SubscriptionPlan.objects.create(**validated_data)

def update_plan(plan: SubscriptionPlan, validated_data: dict) -> SubscriptionPlan:
    """Partial-update a plan. Only supplied fields are changed."""
    for field, value in validated_data.items():
        setattr(plan, field, value)
    plan.save()
    return plan


def get_all_subscriptions() -> list:
    """Admin: all subscriptions across all clients."""
    return (
        ClientSubscription.objects
        .select_related("client", "plan")
        .order_by("-created_at")
    )


# ── Client ────────────────────────────────────────────────────────────────────

def purchase_subscription(user, plan_id: int, billing_cycle: str, auto_renew: bool = True, currency: str = "USD") -> ClientSubscription:
    """
    Create a ClientSubscription with payment_status=PENDING for Stripe recurring checkout.

    Business rules:
    - Client cannot subscribe to the same active plan they are already on.
    - If upgrading (different plan), the old ACTIVE subscription stays ACTIVE
      until Stripe payment is confirmed.
    - Any stale PENDING subscriptions (previous uncompleted attempts) are
      cancelled upfront to keep the DB clean.
    """
    plan = SubscriptionPlan.objects.get(id=plan_id)

    # Check if client already has an ACTIVE subscription
    existing_active = ClientSubscription.objects.filter(
        client=user,
        payment_status=ClientSubscription.PaymentStatus.ACTIVE,
    ).first()

    if existing_active and existing_active.plan.id == plan_id:
        raise serializers.ValidationError(
            {"detail": "You are already subscribed to this plan."}
        )

    amount = _calculate_amount(plan, billing_cycle)

    # Cancel any stale PENDING subscriptions (abandoned Stripe sessions)
    ClientSubscription.objects.filter(
        client=user,
        payment_status=ClientSubscription.PaymentStatus.PENDING,
    ).update(payment_status=ClientSubscription.PaymentStatus.CANCELLED)

    prior_customer_id = (
        ClientSubscription.objects.filter(client=user)
        .exclude(stripe_customer_id__isnull=True)
        .exclude(stripe_customer_id="")
        .order_by("-created_at")
        .values_list("stripe_customer_id", flat=True)
        .first()
    )

    subscription = ClientSubscription.objects.create(
        client             = user,
        plan               = plan,
        billing_cycle      = billing_cycle,
        payment_status     = ClientSubscription.PaymentStatus.PENDING,
        auto_renew         = auto_renew,
        cancel_at_period_end = False,
        amount_paid        = amount,
        currency           = (currency or "USD").upper(),
        stripe_customer_id = prior_customer_id,
    )

    return subscription


def confirm_subscription_payment(user, subscription_id: int) -> ClientSubscription:
    """
    Confirm payment locally (dev/testing only).
    Records PaymentTransaction, activates the PENDING subscription,
    allocates credits, and cancels any other ACTIVE plan.
    """
    try:
        subscription = ClientSubscription.objects.get(
            id=subscription_id, client=user,
        )
    except ClientSubscription.DoesNotExist:
        raise serializers.ValidationError({"detail": "Subscription not found."})

    if subscription.payment_status != ClientSubscription.PaymentStatus.PENDING:
        raise serializers.ValidationError(
            {"detail": f"Subscription is already {subscription.payment_status}."}
        )

    # Record payment transaction preserving the subscription's collected currency
    from payments.services import record_payment_transaction
    from payments.models import PaymentTransaction
    tx_currency = (getattr(subscription, "currency", None) or "INR").upper()
    has_stripe_session = bool(subscription.stripe_session_id)
    record_payment_transaction(
        subscription=subscription,
        amount=subscription.amount_paid,
        currency=tx_currency,
        transaction_type=PaymentTransaction.TransactionType.SUBSCRIPTION_PURCHASE,
        status=PaymentTransaction.Status.SUCCESS,
        payment_gateway="STRIPE" if has_stripe_session else "SIMULATED",
        stripe_session_id=subscription.stripe_session_id or f"sim_{subscription.id}",
        idempotency_key=(
            f"STRIPE_CHECKOUT_{subscription.stripe_session_id}"
            if has_stripe_session
            else f"SIMULATED_CONFIRM_SUB_{subscription.id}"
        ),
    )

    # Activate the new subscription (which allocates credits)
    subscription = _activate_subscription(subscription)

    # Cancel any old ACTIVE subscriptions now that payment is confirmed
    ClientSubscription.objects.filter(
        client=user,
        payment_status=ClientSubscription.PaymentStatus.ACTIVE,
    ).exclude(id=subscription.id).update(
        payment_status=ClientSubscription.PaymentStatus.CANCELLED
    )

    return subscription


def _normalize_stripe_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if not isinstance(value, dict):
        for attr in ("to_dict", "to_dict_recursive", "_to_dict_recursive"):
            converter = getattr(value, attr, None)
            if callable(converter):
                value = converter()
                break
    if isinstance(value, dict):
        return {k: _normalize_stripe_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_stripe_value(item) for item in value]
    return value


def stripe_object_to_dict(obj) -> dict:
    """Convert a Stripe SDK object (v15+ StripeObject or dict) into a plain JSON-safe dict."""
    if obj is None:
        return {}
    plain = _normalize_stripe_value(obj)
    return plain if isinstance(plain, dict) else dict(plain)


def verify_and_confirm_stripe_session(
    user, subscription_id: int, session_id: str = ""
) -> ClientSubscription:
    """
    Verify a completed Stripe Checkout Session directly with Stripe's API
    and activate the subscription idempotently (safe when webhook is delayed
    or when an older client calls /confirm/ without session_id in the body).
    """
    try:
        subscription = ClientSubscription.objects.select_related("plan").get(
            id=subscription_id, client=user
        )
    except ClientSubscription.DoesNotExist:
        raise serializers.ValidationError({"detail": "Subscription not found."})

    if subscription.payment_status == ClientSubscription.PaymentStatus.ACTIVE:
        return subscription

    if subscription.payment_status != ClientSubscription.PaymentStatus.PENDING:
        raise serializers.ValidationError(
            {"detail": f"Subscription is already {subscription.payment_status}."}
        )

    provided_session_id = (session_id or "").strip()
    stored_session_id = (subscription.stripe_session_id or "").strip()
    resolved_session_id = provided_session_id or stored_session_id

    if not resolved_session_id:
        raise serializers.ValidationError(
            {"detail": "No Stripe checkout session found for this subscription."}
        )

    if provided_session_id and stored_session_id and stored_session_id != provided_session_id:
        raise serializers.ValidationError(
            {"detail": "Checkout session does not match this subscription."}
        )

    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        checkout_session = stripe.checkout.Session.retrieve(resolved_session_id)
    except stripe.error.InvalidRequestError:
        raise serializers.ValidationError(
            {"detail": "Invalid Stripe checkout session."}
        )

    session_payload = stripe_object_to_dict(checkout_session)

    meta_sub_id = (session_payload.get("metadata") or {}).get("subscription_id")
    ref_sub_id = session_payload.get("client_reference_id")
    if str(subscription.id) not in {str(meta_sub_id or ""), str(ref_sub_id or "")}:
        raise serializers.ValidationError(
            {"detail": "Checkout session does not belong to this subscription."}
        )

    paid_statuses = {"paid"} if subscription.amount_paid > Decimal("0.00") else {"paid", "no_payment_required"}
    if session_payload.get("payment_status") not in paid_statuses:
        raise serializers.ValidationError(
            {"detail": "Payment has not completed on Stripe yet."}
        )

    stripe_sub_data = None
    sub_obj_or_id = session_payload.get("subscription")
    if isinstance(sub_obj_or_id, dict):
        stripe_sub_data = sub_obj_or_id
    elif sub_obj_or_id:
        stripe_sub_data = _retrieve_stripe_subscription(str(sub_obj_or_id))

    handle_successful_payment(
        subscription.id,
        stripe_session=session_payload,
        stripe_subscription=stripe_sub_data,
    )
    subscription.refresh_from_db()
    return subscription


def handle_successful_payment(
    subscription_id: int,
    stripe_session=None,
    stripe_subscription=None,
):
    """
    Called by the Stripe Webhook (`checkout.session.completed`) or Checkout redirect verification.

    Records PaymentTransaction with idempotency protection, stores recurring Stripe IDs,
    activates the new subscription (allocating credits), and cancels old active plans.
    """
    try:
        subscription = ClientSubscription.objects.select_related('client', 'plan').get(
            id=subscription_id
        )
        from payments.services import record_payment_transaction
        from payments.models import PaymentTransaction

        session_data = stripe_object_to_dict(stripe_session)
        sub_data = stripe_object_to_dict(stripe_subscription)

        session_id = session_data.get('id') or subscription.stripe_session_id or f"sub_{subscription.id}"
        payment_intent = _extract_stripe_id(session_data.get('payment_intent'))
        stripe_sub_id = _extract_stripe_id(session_data.get('subscription')) or _extract_stripe_id(sub_data.get('id'))
        stripe_cust_id = _extract_stripe_id(session_data.get('customer')) or _extract_stripe_id(sub_data.get('customer'))

        if stripe_sub_id and not sub_data:
            sub_data = _retrieve_stripe_subscription(stripe_sub_id)

        tx_currency = (
            session_data.get('currency')
            or getattr(subscription, "currency", None)
            or "USD"
        ).upper()

        update_fields = []
        if tx_currency != subscription.currency:
            subscription.currency = tx_currency
            update_fields.append("currency")
        if stripe_sub_id and subscription.stripe_subscription_id != stripe_sub_id:
            subscription.stripe_subscription_id = stripe_sub_id
            update_fields.append("stripe_subscription_id")
        if stripe_cust_id and subscription.stripe_customer_id != stripe_cust_id:
            subscription.stripe_customer_id = stripe_cust_id
            update_fields.append("stripe_customer_id")

        if update_fields:
            subscription.save(update_fields=[*update_fields, "updated_at"])

        record_payment_transaction(
            subscription=subscription,
            amount=subscription.amount_paid,
            currency=tx_currency,
            transaction_type=PaymentTransaction.TransactionType.SUBSCRIPTION_PURCHASE,
            status=PaymentTransaction.Status.SUCCESS,
            payment_gateway="STRIPE",
            stripe_session_id=session_id,
            stripe_payment_intent_id=payment_intent,
            idempotency_key=f"STRIPE_CHECKOUT_{session_id}",
            raw_response=session_data,
        )

        if subscription.payment_status == ClientSubscription.PaymentStatus.PENDING:
            if stripe_sub_id and not subscription.auto_renew and not bool(sub_data.get("cancel_at_period_end")):
                try:
                    stripe.api_key = settings.STRIPE_SECRET_KEY
                    modified = stripe.Subscription.modify(
                        stripe_sub_id, cancel_at_period_end=True
                    )
                    sub_data = stripe_object_to_dict(modified)
                except Exception as exc:
                    logger.warning(
                        "Failed setting initial cancel_at_period_end for %s: %s",
                        stripe_sub_id,
                        exc,
                    )
                subscription.cancel_at_period_end = True
                subscription.auto_renew = False
                subscription.canceled_at = subscription.canceled_at or timezone.now()
                subscription.save(
                    update_fields=["cancel_at_period_end", "auto_renew", "canceled_at", "updated_at"]
                )

            if sub_data and "cancel_at_period_end" in sub_data:
                cancel_flag = bool(sub_data.get("cancel_at_period_end"))
                if subscription.cancel_at_period_end != cancel_flag or subscription.auto_renew != (not cancel_flag):
                    subscription.cancel_at_period_end = cancel_flag
                    subscription.auto_renew = not cancel_flag
                    subscription.save(
                        update_fields=["cancel_at_period_end", "auto_renew", "updated_at"]
                    )
            elif stripe_sub_id and not subscription.cancel_at_period_end and not subscription.auto_renew:
                subscription.auto_renew = True
                subscription.save(update_fields=["auto_renew", "updated_at"])

            period_end = _extract_subscription_period_end(sub_data)
            _activate_subscription(subscription, expires_at=period_end)
            _cancel_old_active_subscriptions(
                subscription.client,
                exclude_id=subscription.id,
                keep_stripe_sub_id=stripe_sub_id,
            )
    except ClientSubscription.DoesNotExist:
        pass


def _set_subscription_auto_renewal(
    user, subscription_id: int | None, *, enable: bool
) -> tuple[ClientSubscription, bool]:
    """
    Shared helper to turn auto-renewal OFF (`cancel_at_period_end=True`) or
    ON (`cancel_at_period_end=False`) while keeping access ACTIVE until expiry.
    """
    if subscription_id is not None:
        try:
            subscription = ClientSubscription.objects.select_related("plan").get(
                id=subscription_id, client=user
            )
        except ClientSubscription.DoesNotExist:
            raise serializers.ValidationError({"detail": "Subscription not found."})
    else:
        subscription = (
            ClientSubscription.objects.select_related("plan")
            .filter(client=user, payment_status=ClientSubscription.PaymentStatus.ACTIVE)
            .order_by("-started_at")
            .first()
        )
        if not subscription:
            raise serializers.ValidationError({"detail": "No active subscription found."})

    if subscription.payment_status != ClientSubscription.PaymentStatus.ACTIVE:
        raise serializers.ValidationError(
            {"detail": f"Cannot update auto-renewal for a {subscription.payment_status.lower()} subscription."}
        )

    if subscription.expires_at and subscription.expires_at <= timezone.now():
        raise serializers.ValidationError({"detail": "This subscription has already expired."})

    if enable and subscription.auto_renew and not subscription.cancel_at_period_end:
        return subscription, True
    if not enable and subscription.cancel_at_period_end and not subscription.auto_renew:
        return subscription, True

    if not subscription.stripe_subscription_id and subscription.stripe_session_id:
        try:
            stripe.api_key = settings.STRIPE_SECRET_KEY
            session_obj = stripe_object_to_dict(
                stripe.checkout.Session.retrieve(subscription.stripe_session_id)
            )
            recovered_sub_id = _extract_stripe_id(session_obj.get("subscription"))
            recovered_cust_id = _extract_stripe_id(session_obj.get("customer"))
            if recovered_sub_id:
                subscription.stripe_subscription_id = recovered_sub_id
                update_sub_fields = ["stripe_subscription_id", "updated_at"]
                if recovered_cust_id and not subscription.stripe_customer_id:
                    subscription.stripe_customer_id = recovered_cust_id
                    update_sub_fields.append("stripe_customer_id")
                subscription.save(update_fields=update_sub_fields)
        except Exception as exc:
            logger.debug("Could not recover Stripe subscription from session %s: %s", subscription.stripe_session_id, exc)

    if enable and not subscription.stripe_subscription_id and not getattr(settings, "DEBUG", False):
        raise serializers.ValidationError(
            {"detail": "This subscription is not linked to a recurring Stripe subscription. Please subscribe to a plan to enable auto-renewal."}
        )

    period_end = None
    if subscription.stripe_subscription_id:
        stripe.api_key = settings.STRIPE_SECRET_KEY
        try:
            updated_sub = stripe.Subscription.modify(
                subscription.stripe_subscription_id,
                cancel_at_period_end=not enable,
            )
            sub_data = stripe_object_to_dict(updated_sub)
            period_end = _extract_subscription_period_end(sub_data)
        except stripe.error.InvalidRequestError as exc:
            err_msg = str(exc.user_message or str(exc) or "")
            if not enable and ("no such subscription" in err_msg.lower() or "canceled" in err_msg.lower()):
                logger.warning("Proceeding with local auto-renewal disable for %s: %s", subscription.stripe_subscription_id, err_msg)
            else:
                action = "enable" if enable else "cancel"
                raise serializers.ValidationError(
                    {"detail": str(exc.user_message or f"Unable to {action} auto-renewal on Stripe.")}
                )

    subscription.cancel_at_period_end = not enable
    subscription.auto_renew = enable
    subscription.canceled_at = None if enable else (subscription.canceled_at or timezone.now())
    update_fields = ["cancel_at_period_end", "auto_renew", "canceled_at", "updated_at"]
    if period_end:
        subscription.expires_at = period_end
        update_fields.append("expires_at")
    subscription.save(update_fields=update_fields)
    return subscription, False


def cancel_subscription_auto_renewal(
    user, subscription_id: int | None = None
) -> tuple[ClientSubscription, bool]:
    """Turn off automatic renewal immediately via `cancel_at_period_end=True`."""
    return _set_subscription_auto_renewal(user, subscription_id, enable=False)


def resume_subscription_auto_renewal(
    user, subscription_id: int | None = None
) -> tuple[ClientSubscription, bool]:
    """Turn automatic renewal back ON via `cancel_at_period_end=False`."""
    return _set_subscription_auto_renewal(user, subscription_id, enable=True)


def _find_subscription_for_stripe_event(
    stripe_sub_id: str = "",
    meta_sub_id: str = "",
    stripe_session_id: str = "",
) -> ClientSubscription | None:
    if stripe_sub_id:
        sub = (
            ClientSubscription.objects.select_related("client", "plan")
            .filter(stripe_subscription_id=stripe_sub_id)
            .order_by("-created_at")
            .first()
        )
        if sub:
            return sub
    if meta_sub_id:
        sub = (
            ClientSubscription.objects.select_related("client", "plan")
            .filter(id=meta_sub_id)
            .first()
        )
        if sub:
            return sub
    if stripe_session_id:
        from payments.models import PaymentTransaction
        pt = (
            PaymentTransaction.objects.select_related("subscription", "subscription__client", "subscription__plan")
            .filter(stripe_session_id=stripe_session_id)
            .first()
        )
        if pt and pt.subscription:
            return pt.subscription
    return None


def _extract_subscription_id_from_invoice(invoice_data: dict) -> tuple[str, str]:
    stripe_sub_id = _extract_stripe_id(invoice_data.get("subscription"))
    meta_sub_id = str((invoice_data.get("metadata") or {}).get("subscription_id") or "")

    parent_details = (invoice_data.get("parent") or {}).get("subscription_details") or {}
    if not stripe_sub_id:
        stripe_sub_id = _extract_stripe_id(parent_details.get("subscription"))
    if not meta_sub_id:
        meta_sub_id = str((parent_details.get("metadata") or {}).get("subscription_id") or "")

    if not meta_sub_id:
        for line in (invoice_data.get("lines") or {}).get("data") or []:
            if isinstance(line, dict):
                line_meta = (line.get("metadata") or {}).get("subscription_id")
                if line_meta:
                    meta_sub_id = str(line_meta)
                    break

    return stripe_sub_id, meta_sub_id


def handle_stripe_invoice_paid(invoice_obj) -> None:
    """
    Idempotently handle `invoice.paid`:
    - For initial checkout (`subscription_create`): ensure period expiry is synced without duplicate payments.
    - For recurring renewals (`subscription_cycle` / subsequent invoices): record SUBSCRIPTION_RENEWAL
      transaction, extend `expires_at`, grant fresh cycle credits, and notify client.
    """
    invoice_data = stripe_object_to_dict(invoice_obj)
    invoice_id = str(invoice_data.get("id") or "")
    billing_reason = str(invoice_data.get("billing_reason") or "")
    stripe_sub_id, meta_sub_id = _extract_subscription_id_from_invoice(invoice_data)
    subscription = _find_subscription_for_stripe_event(stripe_sub_id, meta_sub_id)
    if not subscription or not invoice_id:
        return

    period_end = _extract_invoice_period_end(invoice_data)

    if billing_reason == "subscription_create":
        if subscription.payment_status == ClientSubscription.PaymentStatus.PENDING:
            handle_successful_payment(
                subscription.id,
                stripe_session={
                    "id": subscription.stripe_session_id or f"inv_{invoice_id}",
                    "currency": invoice_data.get("currency") or subscription.currency,
                    "customer": invoice_data.get("customer") or subscription.stripe_customer_id,
                    "subscription": stripe_sub_id or subscription.stripe_subscription_id,
                },
                stripe_subscription=(
                    {"current_period_end": int(period_end.timestamp()), "cancel_at_period_end": False}
                    if period_end
                    else None
                ),
            )
        elif period_end and (not subscription.expires_at or period_end > subscription.expires_at):
            subscription.expires_at = period_end
            subscription.save(update_fields=["expires_at", "updated_at"])
        return

    from payments.models import PaymentTransaction
    from payments.services import record_payment_transaction, grant_renewal_cycle_credits

    invoice_key = f"STRIPE_INVOICE_{invoice_id}"
    with transaction.atomic():
        locked_sub = (
            ClientSubscription.objects.select_for_update()
            .select_related("client", "plan")
            .get(id=subscription.id)
        )
        if PaymentTransaction.objects.filter(
            idempotency_key=invoice_key,
            status=PaymentTransaction.Status.SUCCESS,
        ).exists():
            return

        now = timezone.now()
        raw_paid = invoice_data.get("amount_paid")
        if raw_paid is not None:
            paid_amount = (Decimal(str(raw_paid)) / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            paid_amount = locked_sub.amount_paid

        tx_currency = (invoice_data.get("currency") or locked_sub.currency or "USD").upper()
        next_expiry = period_end or _calculate_expiry(
            locked_sub.billing_cycle,
            from_dt=max(now, locked_sub.expires_at or now),
        )

        locked_sub.payment_status = ClientSubscription.PaymentStatus.ACTIVE
        locked_sub.auto_renew = not bool(locked_sub.cancel_at_period_end)
        locked_sub.expires_at = next_expiry
        locked_sub.cycle_started_at = now
        locked_sub.renewal_count += 1
        locked_sub.amount_paid = paid_amount
        locked_sub.currency = tx_currency
        if stripe_sub_id and not locked_sub.stripe_subscription_id:
            locked_sub.stripe_subscription_id = stripe_sub_id
        locked_sub.save(
            update_fields=[
                "payment_status",
                "auto_renew",
                "expires_at",
                "cycle_started_at",
                "renewal_count",
                "amount_paid",
                "currency",
                "stripe_subscription_id",
                "updated_at",
            ]
        )

        record_payment_transaction(
            subscription=locked_sub,
            amount=paid_amount,
            currency=tx_currency,
            transaction_type=PaymentTransaction.TransactionType.SUBSCRIPTION_RENEWAL,
            status=PaymentTransaction.Status.SUCCESS,
            payment_gateway="STRIPE",
            stripe_session_id=locked_sub.stripe_session_id or invoice_id,
            stripe_payment_intent_id=_extract_stripe_id(invoice_data.get("payment_intent")),
            idempotency_key=invoice_key,
            raw_response=invoice_data,
        )

        grant_renewal_cycle_credits(
            locked_sub,
            invoice_id=invoice_id,
            cycle_number=locked_sub.renewal_count + 1,
        )

        from notifications.models import Notification
        from notifications.services import create_notification
        create_notification(
            recipient=locked_sub.client,
            notification_type=Notification.NotificationType.SUBSCRIPTION_RENEWED,
            related_object_id=locked_sub.id,
        )


def handle_stripe_invoice_payment_failed(invoice_obj) -> None:
    """Record renewal/invoice failure idempotently and notify the client."""
    invoice_data = stripe_object_to_dict(invoice_obj)
    invoice_id = str(invoice_data.get("id") or "")
    stripe_sub_id, meta_sub_id = _extract_subscription_id_from_invoice(invoice_data)
    subscription = _find_subscription_for_stripe_event(stripe_sub_id, meta_sub_id)
    if not subscription:
        return

    from payments.models import PaymentTransaction
    from payments.services import handle_failed_payment_transaction

    tx_ref = invoice_id or stripe_sub_id or str(subscription.id)
    fail_key = f"PAYMENT_FAIL_STRIPE_{tx_ref}"
    already_recorded = PaymentTransaction.objects.filter(idempotency_key=fail_key).exists()

    reason = (
        (invoice_data.get("last_finalization_error") or {}).get("message")
        or "Recurring subscription payment failed."
    )

    handle_failed_payment_transaction(
        subscription=subscription,
        reason=reason,
        payment_gateway="STRIPE",
        stripe_session_id=invoice_id or subscription.stripe_session_id or "",
        stripe_payment_intent_id=_extract_stripe_id(invoice_data.get("payment_intent")),
        raw_response=invoice_data,
    )

    if not already_recorded:
        from notifications.models import Notification
        from notifications.services import create_notification
        create_notification(
            recipient=subscription.client,
            notification_type=Notification.NotificationType.SUBSCRIPTION_PAYMENT_FAILED,
            related_object_id=subscription.id,
        )


def handle_stripe_subscription_updated(sub_obj) -> None:
    """Sync `cancel_at_period_end`, `auto_renew`, period expiry, and Stripe status."""
    sub_data = stripe_object_to_dict(sub_obj)
    stripe_sub_id = _extract_stripe_id(sub_data.get("id"))
    meta_sub_id = str((sub_data.get("metadata") or {}).get("subscription_id") or "")
    subscription = _find_subscription_for_stripe_event(stripe_sub_id, meta_sub_id)
    if not subscription:
        return

    stripe_status = str(sub_data.get("status") or "").lower()
    cancel_flag = bool(sub_data.get("cancel_at_period_end", False))
    period_end = _extract_subscription_period_end(sub_data)
    canceled_ts = _timestamp_to_aware_dt(sub_data.get("canceled_at"))

    update_fields = ["cancel_at_period_end", "auto_renew", "updated_at"]
    subscription.cancel_at_period_end = cancel_flag

    if cancel_flag and not subscription.canceled_at:
        subscription.canceled_at = canceled_ts or timezone.now()
        update_fields.append("canceled_at")
    elif not cancel_flag and subscription.canceled_at and stripe_status in ("active", "trialing"):
        subscription.canceled_at = None
        update_fields.append("canceled_at")

    if period_end:
        subscription.expires_at = period_end
        update_fields.append("expires_at")

    if stripe_status in ("active", "trialing"):
        subscription.payment_status = ClientSubscription.PaymentStatus.ACTIVE
        subscription.auto_renew = not cancel_flag
        update_fields.append("payment_status")
    elif stripe_status == "canceled":
        now = timezone.now()
        ended_ts = _timestamp_to_aware_dt(sub_data.get("ended_at")) or now
        subscription.auto_renew = False
        subscription.payment_status = (
            ClientSubscription.PaymentStatus.EXPIRED
            if cancel_flag or subscription.cancel_at_period_end
            else ClientSubscription.PaymentStatus.CANCELLED
        )
        if not subscription.expires_at or subscription.expires_at > now:
            subscription.expires_at = min(ended_ts, now)
            update_fields.append("expires_at")
        update_fields.append("payment_status")
    elif stripe_status == "unpaid":
        subscription.auto_renew = False
        subscription.payment_status = ClientSubscription.PaymentStatus.FAILED
        update_fields.append("payment_status")
    else:
        subscription.auto_renew = False

    subscription.save(update_fields=update_fields)

    if subscription.payment_status in (
        ClientSubscription.PaymentStatus.EXPIRED,
        ClientSubscription.PaymentStatus.CANCELLED,
    ):
        from payments.services import expire_unused_period_credits
        expire_unused_period_credits(subscription.client, subscription)


def handle_stripe_subscription_deleted(sub_obj) -> None:
    """Mark subscription ended when Stripe triggers `customer.subscription.deleted`."""
    sub_data = stripe_object_to_dict(sub_obj)
    stripe_sub_id = _extract_stripe_id(sub_data.get("id"))
    meta_sub_id = str((sub_data.get("metadata") or {}).get("subscription_id") or "")
    subscription = _find_subscription_for_stripe_event(stripe_sub_id, meta_sub_id)
    if not subscription:
        return

    if subscription.payment_status in (
        ClientSubscription.PaymentStatus.EXPIRED,
        ClientSubscription.PaymentStatus.CANCELLED,
    ):
        return

    now = timezone.now()
    cancel_flag = bool(sub_data.get("cancel_at_period_end", subscription.cancel_at_period_end))
    ended_dt = _timestamp_to_aware_dt(sub_data.get("ended_at")) or now
    subscription.auto_renew = False
    subscription.canceled_at = subscription.canceled_at or _timestamp_to_aware_dt(sub_data.get("canceled_at")) or now
    subscription.payment_status = (
        ClientSubscription.PaymentStatus.EXPIRED
        if cancel_flag
        else ClientSubscription.PaymentStatus.CANCELLED
    )
    if not subscription.expires_at or subscription.expires_at > now:
        subscription.expires_at = min(ended_dt, now)
    subscription.save(
        update_fields=["auto_renew", "canceled_at", "payment_status", "expires_at", "updated_at"]
    )

    from payments.services import expire_unused_period_credits
    expire_unused_period_credits(subscription.client, subscription)


def get_current_subscription(user) -> ClientSubscription | None:
    """Return the client's current ACTIVE subscription, releasing any due 28-day credits."""
    sub = (
        ClientSubscription.objects
        .select_related("plan")
        .filter(client=user, payment_status=ClientSubscription.PaymentStatus.ACTIVE)
        .order_by("-started_at")
        .first()
    )
    if sub:
        from payments.services import check_and_allocate_period_credits
        check_and_allocate_period_credits(user, sub)
    return sub


def get_subscription_history(user) -> list:
    """Return all subscriptions for a client, newest first."""
    return (
        ClientSubscription.objects
        .select_related("plan")
        .filter(client=user)
        .order_by("-created_at")
    )
