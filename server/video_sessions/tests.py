from datetime import date, time, timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from client.models import ClientProfile
from group_workouts.models import GroupWorkout, GroupWorkoutParticipant, GroupWorkoutSession
from payments.constants import GROUP_WORKOUT_PERIOD_CREDITS, PERSONAL_TRAINING_PERIOD_CREDITS
from payments.models import SubscriptionCreditLedger, TrainerEarning, TrainerWallet
from payments.services import record_session_credit_consumption
from scheduling.models import PersonalTrainingSession, TrainerSlot
from subscriptions.models import ClientSubscription, SubscriptionPlan
from video_sessions.models import VideoSession
from video_sessions.services import end_video_session


class VideoSessionCompletionEarningsTests(TestCase):
    """Ensure ending a live video session atomically marks completion and credits trainer earnings."""

    def setUp(self):
        self.trainer = User.objects.create_user(
            email="video_trainer@fitnexa.com",
            password="TestPassword123!",
            role=User.Role.TRAINER,
        )
        self.client_user = User.objects.create_user(
            email="video_client@fitnexa.com",
            password="TestPassword123!",
            role=User.Role.CLIENT,
        )
        self.client_profile = ClientProfile.objects.create(
            user=self.client_user,
            first_name="Video",
            last_name="Client",
            session_credits=PERSONAL_TRAINING_PERIOD_CREDITS,
            group_session_credits=GROUP_WORKOUT_PERIOD_CREDITS,
        )

        self.premium_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.PREMIUM,
            price_monthly=Decimal("84.00"),
            price_yearly=Decimal("840.00"),
            features=["12 1-on-1 Sessions"],
            is_active=True,
        )
        self.group_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.GROUP,
            price_monthly=Decimal("60.00"),
            price_yearly=Decimal("600.00"),
            features=["16 Group Workouts"],
            is_active=True,
        )

    def test_ending_personal_video_session_credits_trainer_wallet_in_inr(self):
        sub = ClientSubscription.objects.create(
            client=self.client_user,
            plan=self.premium_plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.ACTIVE,
            amount_paid=Decimal("84.00"),
            currency="USD",
            started_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=28),
        )
        SubscriptionCreditLedger.objects.create(
            client=self.client_user,
            subscription=sub,
            credit_type=SubscriptionCreditLedger.CreditType.PERSONAL_TRAINING,
            action=SubscriptionCreditLedger.Action.ALLOCATED,
            amount=PERSONAL_TRAINING_PERIOD_CREDITS,
            period_number=1,
            balance_after=PERSONAL_TRAINING_PERIOD_CREDITS,
            reason="Test grant",
            idempotency_key=f"SUB_{sub.id}_GRANT",
        )

        slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=date.today(),
            start_time=time(9, 0),
            end_time=time(10, 0),
            status=TrainerSlot.Status.BOOKED,
        )
        ps = PersonalTrainingSession.objects.create(
            client=self.client_user,
            trainer=self.trainer,
            slot=slot,
            date=slot.date,
            start_time=slot.start_time,
            end_time=slot.end_time,
            status=PersonalTrainingSession.Status.BOOKED,
        )
        self.client_profile.session_credits -= 1
        self.client_profile.save(update_fields=["session_credits"])
        record_session_credit_consumption(client=self.client_user, session=ps, session_type="PERSONAL")

        vs = VideoSession.objects.create(
            personal_session=ps,
            room_name=f"fitnexa-pt-{ps.id}",
            status=VideoSession.Status.LIVE,
            started_at=timezone.now() - timedelta(minutes=15),
        )

        ended_vs = end_video_session(self.trainer, vs.id)
        ps.refresh_from_db()
        wallet = TrainerWallet.objects.get(trainer=self.trainer)
        earning = TrainerEarning.objects.filter(personal_session=ps).first()

        self.assertEqual(ended_vs.status, VideoSession.Status.ENDED)
        self.assertEqual(ps.status, PersonalTrainingSession.Status.COMPLETED)
        self.assertIsNotNone(earning)
        self.assertEqual(earning.gross_amount, Decimal("588.00"))
        self.assertEqual(earning.platform_fee, Decimal("117.60"))
        self.assertEqual(earning.trainer_amount, Decimal("470.40"))
        self.assertEqual(wallet.available_balance, Decimal("470.40"))

        # Repeating end_video_session remains idempotent
        end_video_session(self.trainer, vs.id)
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_balance, Decimal("470.40"))
        self.assertEqual(TrainerEarning.objects.filter(personal_session=ps).count(), 1)

    def test_ending_group_video_session_credits_trainer_wallet_in_inr(self):
        sub = ClientSubscription.objects.create(
            client=self.client_user,
            plan=self.group_plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.ACTIVE,
            amount_paid=Decimal("60.00"),
            currency="USD",
            started_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=28),
        )
        SubscriptionCreditLedger.objects.create(
            client=self.client_user,
            subscription=sub,
            credit_type=SubscriptionCreditLedger.CreditType.GROUP_WORKOUT,
            action=SubscriptionCreditLedger.Action.ALLOCATED,
            amount=GROUP_WORKOUT_PERIOD_CREDITS,
            period_number=1,
            balance_after=GROUP_WORKOUT_PERIOD_CREDITS,
            reason="Test group grant",
            idempotency_key=f"SUB_{sub.id}_GROUP_GRANT",
        )

        gw = GroupWorkout.objects.create(trainer=self.trainer, title="HIIT Group", capacity=10)
        gs = GroupWorkoutSession.objects.create(
            group_workout=gw,
            date=date.today(),
            start_time=time(18, 0),
            end_time=time(19, 0),
            status=GroupWorkoutSession.Status.SCHEDULED,
        )
        GroupWorkoutParticipant.objects.create(session=gs, client=self.client_user, status=GroupWorkoutParticipant.Status.JOINED)

        vs = VideoSession.objects.create(
            group_session=gs,
            room_name=f"fitnexa-gw-{gs.id}",
            status=VideoSession.Status.LIVE,
            started_at=timezone.now() - timedelta(minutes=20),
        )

        end_video_session(self.trainer, vs.id)
        gs.refresh_from_db()
        wallet = TrainerWallet.objects.get(trainer=self.trainer)
        earning = TrainerEarning.objects.filter(group_session=gs).first()

        # $60 * ₹84 = ₹5,040 -> / 16 = ₹315.00 gross -> 20% = ₹63.00, 80% = ₹252.00
        self.assertEqual(gs.status, GroupWorkoutSession.Status.COMPLETED)
        self.assertIsNotNone(earning)
        self.assertEqual(earning.gross_amount, Decimal("315.00"))
        self.assertEqual(earning.platform_fee, Decimal("63.00"))
        self.assertEqual(earning.trainer_amount, Decimal("252.00"))
        self.assertEqual(wallet.available_balance, Decimal("252.00"))
