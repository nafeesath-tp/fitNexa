from decimal import Decimal, ROUND_HALF_UP
from django.db import migrations, transaction
from payments.constants import convert_to_inr, PERSONAL_TRAINING_PERIOD_CREDITS


def normalize_usd_payments_and_earnings(apps, schema_editor):
    PaymentTransaction = apps.get_model("payments", "PaymentTransaction")
    ClientSubscription = apps.get_model("subscriptions", "ClientSubscription")
    SubscriptionCreditLedger = apps.get_model("payments", "SubscriptionCreditLedger")
    TrainerEarning = apps.get_model("payments", "TrainerEarning")
    TrainerWallet = apps.get_model("payments", "TrainerWallet")
    WalletTransaction = apps.get_model("payments", "WalletTransaction")

    # 1. Fix mislabeled USD PaymentTransactions (e.g. $84 stored as 'INR' via local confirm)
    PaymentTransaction.objects.filter(
        subscription__currency="USD",
        currency="INR",
        amount__gt=0,
        amount__lt=Decimal("2000.00"),
    ).update(currency="USD")

    # 2. Convert legacy unconverted USD-based personal session earnings into INR
    pt_types = ("PERSONAL_SESSION", "PERSONAL_LATE_CANCELLATION", "PERSONAL_NO_SHOW")
    legacy_earnings = (
        TrainerEarning.objects
        .filter(earning_type__in=pt_types, gross_amount__lt=Decimal("50.00"))
        .order_by("id")
    )

    with transaction.atomic():
        for earning in legacy_earnings:
            sub = None
            if earning.personal_session_id:
                ledger = (
                    SubscriptionCreditLedger.objects
                    .filter(personal_session_id=earning.personal_session_id, action="CONSUMED")
                    .select_related("subscription")
                    .first()
                )
                if ledger and ledger.subscription:
                    sub = ledger.subscription

            if not sub and earning.client_id:
                sub = (
                    ClientSubscription.objects
                    .filter(client_id=earning.client_id, currency="USD")
                    .order_by("-started_at", "-created_at")
                    .first()
                )

            if not sub or (sub.currency or "").upper() != "USD":
                continue

            period_amount_inr = convert_to_inr(sub.amount_paid, "USD")
            if sub.billing_cycle == "YEARLY":
                period_amount_inr = (period_amount_inr / Decimal("13.00")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

            gross_inr = (period_amount_inr / Decimal(str(PERSONAL_TRAINING_PERIOD_CREDITS))).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            platform_fee_inr = (
                gross_inr * (earning.platform_commission_rate / Decimal("100.00"))
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            trainer_share_inr = gross_inr - platform_fee_inr

            delta = trainer_share_inr - earning.trainer_amount
            if delta <= Decimal("0.00"):
                continue

            earning.gross_amount = gross_inr
            earning.platform_fee = platform_fee_inr
            earning.trainer_amount = trainer_share_inr
            earning.save(update_fields=["gross_amount", "platform_fee", "trainer_amount", "updated_at"])

            wallet = TrainerWallet.objects.select_for_update().filter(trainer_id=earning.trainer_id).first()
            if not wallet:
                continue

            if earning.status == "AVAILABLE":
                wallet.available_balance += delta
                wallet.total_earned += delta
                wallet.save(update_fields=["available_balance", "total_earned", "updated_at"])
                WalletTransaction.objects.get_or_create(
                    idempotency_key=f"WT_USD_INR_NORM_{earning.id}",
                    defaults={
                        "wallet": wallet,
                        "transaction_type": "CREDIT_EARNING",
                        "amount": delta,
                        "balance_after": wallet.available_balance,
                        "earning": earning,
                        "reference_id": str(earning.id),
                        "description": f"USD to INR adjustment (+₹{delta}) for Earning #{earning.id}",
                    },
                )
            elif earning.status == "PENDING":
                wallet.pending_earnings += delta
                wallet.total_earned += delta
                wallet.save(update_fields=["pending_earnings", "total_earned", "updated_at"])


class Migration(migrations.Migration):

    dependencies = [
        ("payments", "0004_alter_wallettransaction_transaction_type"),
        ("subscriptions", "0004_clientsubscription_currency"),
    ]

    operations = [
        migrations.RunPython(normalize_usd_payments_and_earnings, migrations.RunPython.noop),
    ]
