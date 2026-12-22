from decimal import Decimal

from rest_framework import serializers

from .models import SubscriptionPlan, ClientSubscription
from .services import calculate_yearly_price, infer_yearly_discount_percent


# ── Plan serialisers ──────────────────────────────────────────────────────────

class SubscriptionPlanSerializer(serializers.ModelSerializer):
    """Read-only public plan listing — used by the client plans page."""

    regular_yearly_price = serializers.SerializerMethodField()
    yearly_savings_amount = serializers.SerializerMethodField()

    class Meta:
        model  = SubscriptionPlan
        fields = [
            "id", "name", "price_monthly", "yearly_discount_percent",
            "price_yearly", "regular_yearly_price", "yearly_savings_amount",
            "features", "is_active",
        ]
        read_only_fields = fields

    def get_regular_yearly_price(self, obj):
        return str((obj.price_monthly * Decimal("12")).quantize(Decimal("0.01")))

    def get_yearly_savings_amount(self, obj):
        regular = obj.price_monthly * Decimal("12")
        savings = max(Decimal("0.00"), (regular - obj.price_yearly).quantize(Decimal("0.01")))
        return str(savings)


class AdminSubscriptionPlanSerializer(serializers.ModelSerializer):
    """
    Full plan serialiser for admin CRUD.

    Admin provides price_monthly and yearly_discount_percent (0–100);
    price_yearly is automatically calculated (while still accepting
    legacy callers that supply price_yearly directly).
    """

    regular_yearly_price = serializers.SerializerMethodField()
    yearly_savings_amount = serializers.SerializerMethodField()

    class Meta:
        model  = SubscriptionPlan
        fields = [
            "id", "name", "price_monthly", "yearly_discount_percent",
            "price_yearly", "regular_yearly_price", "yearly_savings_amount",
            "features", "is_active", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "price_yearly": {"required": False},
            "yearly_discount_percent": {"required": False},
        }

    def get_regular_yearly_price(self, obj):
        return str((obj.price_monthly * Decimal("12")).quantize(Decimal("0.01")))

    def get_yearly_savings_amount(self, obj):
        regular = obj.price_monthly * Decimal("12")
        savings = max(Decimal("0.00"), (regular - obj.price_yearly).quantize(Decimal("0.01")))
        return str(savings)

    def validate_features(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError("features must be a JSON list of strings.")
        if not all(isinstance(item, str) for item in value):
            raise serializers.ValidationError("Every feature must be a string.")
        return value

    def validate_price_monthly(self, value):
        if value < 0:
            raise serializers.ValidationError("Monthly price cannot be negative.")
        return value

    def validate_price_yearly(self, value):
        if value < 0:
            raise serializers.ValidationError("Yearly price cannot be negative.")
        return value

    def validate_yearly_discount_percent(self, value):
        if value < Decimal("0.00") or value > Decimal("100.00"):
            raise serializers.ValidationError("Yearly discount must be between 0% and 100%.")
        return value

    def validate(self, attrs):
        monthly = attrs.get(
            "price_monthly",
            self.instance.price_monthly if self.instance is not None else Decimal("0.00"),
        )
        has_discount = "yearly_discount_percent" in attrs
        has_yearly = "price_yearly" in attrs

        if has_discount:
            attrs["price_yearly"] = calculate_yearly_price(
                monthly, attrs["yearly_discount_percent"]
            )
        elif has_yearly:
            attrs["yearly_discount_percent"] = infer_yearly_discount_percent(
                monthly, attrs["price_yearly"]
            )
        elif self.instance is not None and "price_monthly" in attrs:
            attrs["price_yearly"] = calculate_yearly_price(
                monthly, self.instance.yearly_discount_percent
            )
        elif self.instance is None:
            discount = Decimal("0.00")
            attrs["yearly_discount_percent"] = discount
            attrs["price_yearly"] = calculate_yearly_price(monthly, discount)

        return attrs


# ── Subscription serialisers ──────────────────────────────────────────────────

class ClientSubscriptionSerializer(serializers.ModelSerializer):
    """
    Full subscription record for client history / current view.
    Nests a lightweight plan snapshot so the client page doesn't need
    a second API call.
    """

    plan = SubscriptionPlanSerializer(read_only=True)
    is_currently_active = serializers.BooleanField(read_only=True)
    status_label = serializers.SerializerMethodField()

    class Meta:
        model  = ClientSubscription
        fields = [
            "id", "plan", "billing_cycle", "payment_status", "status_label",
            "auto_renew", "cancel_at_period_end", "canceled_at",
            "renewal_count", "amount_paid", "currency",
            "stripe_subscription_id", "stripe_customer_id",
            "started_at", "expires_at",
            "is_currently_active", "created_at",
        ]
        read_only_fields = fields

    def get_status_label(self, obj):
        if obj.payment_status == ClientSubscription.PaymentStatus.ACTIVE:
            if obj.cancel_at_period_end or not obj.auto_renew:
                return "Active until expiry"
            return "Active"
        return obj.get_payment_status_display()


class PurchaseSubscriptionSerializer(serializers.Serializer):
    """
    Validates client purchase intent.

    plan_id       — the plan being purchased
    billing_cycle — MONTHLY or YEARLY
    auto_renew    — optional, defaults to True for recurring billing
    """

    plan_id = serializers.IntegerField()
    billing_cycle = serializers.ChoiceField(
        choices=ClientSubscription.BillingCycle.choices,
        default=ClientSubscription.BillingCycle.MONTHLY,
    )
    auto_renew = serializers.BooleanField(default=True)

    def validate_plan_id(self, value):
        try:
            SubscriptionPlan.objects.get(id=value, is_active=True)
        except SubscriptionPlan.DoesNotExist:
            raise serializers.ValidationError("Plan not found or is no longer active.")
        return value


# ── Admin overview ────────────────────────────────────────────────────────────

class AdminClientSubscriptionSerializer(serializers.ModelSerializer):
    """Admin view: subscription + who it belongs to."""

    plan_name      = serializers.CharField(source="plan.name",    read_only=True)
    client_email   = serializers.EmailField(source="client.email", read_only=True)
    is_currently_active = serializers.BooleanField(read_only=True)
    status_label = serializers.SerializerMethodField()

    class Meta:
        model  = ClientSubscription
        fields = [
            "id", "client_email", "plan_name", "billing_cycle",
            "payment_status", "status_label", "auto_renew",
            "cancel_at_period_end", "canceled_at", "renewal_count",
            "amount_paid", "currency", "stripe_subscription_id",
            "started_at", "expires_at", "is_currently_active", "created_at",
        ]
        read_only_fields = fields

    def get_status_label(self, obj):
        if obj.payment_status == ClientSubscription.PaymentStatus.ACTIVE:
            if obj.cancel_at_period_end or not obj.auto_renew:
                return "Active until expiry"
            return "Active"
        return obj.get_payment_status_display()
