from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import EmailOTP, Specialization, TrainerProfile, User
from accounts.services import signup_user, verify_otp
from ai_plans.models import AIPlanRequest
from ai_plans.services import assign_ai_plans_to_client
from chat.models import Conversation
from client.models import ClientProfile
from client_management.models import TrainerAssignment
from diet_plans.models import DietPlan
from fitNexa.asgi import application
from group_workouts.models import GroupWorkout, GroupWorkoutSession
from group_workouts.services import join_group_session
from notifications.models import Notification
from notifications.services import create_notification
from notifications.tasks import send_upcoming_session_reminders
from payments.constants import PERSONAL_TRAINING_PERIOD_CREDITS
from payments.models import SubscriptionCreditLedger, TrainerWallet
from payments.services import request_trainer_payout
from scheduling.models import PersonalTrainingSession, TrainerSlot
from scheduling.services import book_session, cancel_session, reschedule_session
from subscriptions.models import ClientSubscription, SubscriptionPlan
from subscriptions.services import confirm_subscription_payment
from trainer.services import submit_trainer_onboarding
from workout_plans.models import WorkoutPlan

NT = Notification.NotificationType


class NotificationSystemTests(TestCase):
    """End-to-end verification of Notification model, APIs, WebSocket consumer, and all 19 triggers."""

    def setUp(self):
        self.api_client = APIClient()
        self.admin = User.objects.create_user(
            email="notif_admin@fitnexa.com",
            password="Password123!",
            role=User.Role.ADMIN,
            is_verified=True,
        )
        self.trainer = User.objects.create_user(
            email="notif_trainer@fitnexa.com",
            password="Password123!",
            role=User.Role.TRAINER,
            is_verified=True,
        )
        self.client_user = User.objects.create_user(
            email="notif_client@fitnexa.com",
            password="Password123!",
            role=User.Role.CLIENT,
            is_verified=True,
        )
        self.client_profile = ClientProfile.objects.create(
            user=self.client_user,
            first_name="Nora",
            last_name="Client",
            session_credits=12,
        )
        self.specialization = Specialization.objects.create(
            name="Strength Training",
            is_active=True,
        )
        TrainerAssignment.objects.create(
            client=self.client_user,
            trainer=self.trainer,
            is_active=True,
        )
        self.premium_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.PREMIUM,
            price_monthly=Decimal("84.00"),
            price_yearly=Decimal("840.00"),
            features=["12 Sessions"],
            is_active=True,
        )

    def test_notification_api_permissions_and_read_actions(self):
        n1 = Notification.objects.create(
            recipient=self.client_user,
            title="Test 1",
            message="Msg 1",
            notification_type=NT.BOOKING_CONFIRMED,
            redirect_url="/client/booking",
        )
        n2 = Notification.objects.create(
            recipient=self.client_user,
            title="Test 2",
            message="Msg 2",
            notification_type=NT.SUBSCRIPTION_ACTIVATED,
            redirect_url="/client/plans",
        )
        other = Notification.objects.create(
            recipient=self.trainer,
            title="Trainer Only",
            message="Hidden",
            notification_type=NT.TRAINER_APPROVED,
        )

        # Unauthenticated rejected
        unauth_res = self.api_client.get(reverse("notification-list"))
        self.assertEqual(unauth_res.status_code, status.HTTP_401_UNAUTHORIZED)

        self.api_client.force_authenticate(user=self.client_user)
        list_res = self.api_client.get(reverse("notification-list"))
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.data["unread_count"], 2)
        self.assertEqual(len(list_res.data["notifications"]), 2)

        # Cannot mark another user's notification read
        forbidden_res = self.api_client.patch(
            reverse("notification-mark-read", kwargs={"pk": other.id})
        )
        self.assertEqual(forbidden_res.status_code, status.HTTP_404_NOT_FOUND)

        # Mark one as read
        read_res = self.api_client.patch(
            reverse("notification-mark-read", kwargs={"pk": n1.id})
        )
        self.assertEqual(read_res.status_code, status.HTTP_200_OK)
        self.assertTrue(read_res.data["notification"]["is_read"])
        self.assertEqual(read_res.data["unread_count"], 1)

        # Unread count endpoint
        count_res = self.api_client.get(reverse("notification-unread-count"))
        self.assertEqual(count_res.data["unread_count"], 1)

        # Mark all as read
        all_res = self.api_client.patch(reverse("notification-mark-all-read"))
        self.assertEqual(all_res.status_code, status.HTTP_200_OK)
        self.assertEqual(all_res.data["unread_count"], 0)
        n2.refresh_from_db()
        self.assertTrue(n2.is_read)

    def test_registration_notifies_admin_only_after_otp_verification(self):
        with patch("accounts.services.send_otp_email"):
            new_client = signup_user(
                {
                    "email": "pending_client@fitnexa.com",
                    "password": "Password123!",
                    "role": User.Role.CLIENT,
                }
            )
            new_trainer = signup_user(
                {
                    "email": "pending_trainer@fitnexa.com",
                    "password": "Password123!",
                    "role": User.Role.TRAINER,
                }
            )

        # Option B: No admin notification before OTP verification
        self.assertFalse(
            Notification.objects.filter(
                recipient=self.admin,
                notification_type__in=[NT.NEW_CLIENT_REGISTERED, NT.NEW_TRAINER_REGISTERED],
            ).exists()
        )

        client_otp = EmailOTP.objects.get(user=new_client).otp
        trainer_otp = EmailOTP.objects.get(user=new_trainer).otp
        verify_otp({"email": new_client.email, "otp": client_otp})
        verify_otp({"email": new_trainer.email, "otp": trainer_otp})

        admin_types = list(
            Notification.objects.filter(recipient=self.admin).values_list("notification_type", flat=True)
        )
        self.assertIn(NT.NEW_CLIENT_REGISTERED, admin_types)
        self.assertIn(NT.NEW_TRAINER_REGISTERED, admin_types)

    def test_onboarding_approval_subscription_payment_and_payout_notifications(self):
        # 1. Trainer onboarding submits -> Admin notified
        profile = submit_trainer_onboarding(
            self.trainer,
            {
                "first_name": "Alex",
                "last_name": "Trainer",
                "phone": "9876543210",
                "bio": "Certified personal trainer for strength.",
                "experience": 5,
                "specialization": self.specialization,
                "certificate": "certificates/test.pdf",
            },
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.admin,
                notification_type=NT.TRAINER_ONBOARDING_SUBMITTED,
                related_object_id=profile.id,
            ).exists()
        )

        # 2. Admin approves trainer -> Trainer notified
        self.api_client.force_authenticate(user=self.admin)
        approve_res = self.api_client.patch(
            f"/api/admin/trainers/{profile.id}/status/",
            {"approval_status": TrainerProfile.ApprovalStatus.APPROVED},
            format="json",
        )
        self.assertEqual(approve_res.status_code, status.HTTP_200_OK)
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.trainer,
                notification_type=NT.TRAINER_APPROVED,
                related_object_id=profile.id,
            ).exists()
        )

        # 3. Subscription purchase + payment -> Admin (2 notifications) + Client (1 notification)
        sub = ClientSubscription.objects.create(
            client=self.client_user,
            plan=self.premium_plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.PENDING,
            amount_paid=Decimal("84.00"),
            currency="USD",
            stripe_session_id="cs_notif_sub_1",
        )
        confirm_subscription_payment(self.client_user, sub.id)

        self.assertTrue(
            Notification.objects.filter(
                recipient=self.admin,
                notification_type=NT.SUBSCRIPTION_PURCHASED,
                related_object_id=sub.id,
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.admin,
                notification_type=NT.PAYMENT_RECEIVED,
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.client_user,
                notification_type=NT.SUBSCRIPTION_ACTIVATED,
                related_object_id=sub.id,
            ).exists()
        )

        # 4. Trainer payout request -> Admin notified
        TrainerWallet.objects.create(trainer=self.trainer, available_balance=Decimal("1000.00"))
        payout = request_trainer_payout(self.trainer, Decimal("500.00"))
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.admin,
                notification_type=NT.TRAINER_PAYOUT_REQUESTED,
                related_object_id=payout.id,
            ).exists()
        )

    def test_booking_reschedule_cancel_group_chat_ai_and_session_reminder(self):
        # Create active subscription for booking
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
            reason="Test allocation",
            idempotency_key=f"NOTIF_GRANT_{sub.id}",
        )

        slot_date = timezone.localdate() + timedelta(days=2)
        s1 = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=slot_date,
            start_time=time(9, 0),
            end_time=time(10, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        s2 = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=slot_date,
            start_time=time(11, 0),
            end_time=time(12, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )

        # Book session -> Trainer SESSION_BOOKED + Client BOOKING_CONFIRMED
        session = book_session(self.client_user, s1.id)
        self.assertTrue(
            Notification.objects.filter(recipient=self.trainer, notification_type=NT.SESSION_BOOKED).exists()
        )
        self.assertTrue(
            Notification.objects.filter(recipient=self.client_user, notification_type=NT.BOOKING_CONFIRMED).exists()
        )

        # Reschedule session -> Client SESSION_RESCHEDULED
        reschedule_session(self.client_user, session.id, s2.id)
        self.assertTrue(
            Notification.objects.filter(recipient=self.client_user, notification_type=NT.SESSION_RESCHEDULED).exists()
        )

        # Client cancels session -> Client BOOKING_CANCELLED + Trainer SESSION_CANCELLED_BY_CLIENT
        cancel_session(self.client_user, session.id, is_trainer=False)
        self.assertTrue(
            Notification.objects.filter(recipient=self.client_user, notification_type=NT.BOOKING_CANCELLED).exists()
        )
        self.assertTrue(
            Notification.objects.filter(recipient=self.trainer, notification_type=NT.SESSION_CANCELLED_BY_CLIENT).exists()
        )

        # Client joins group workout -> Trainer GROUP_WORKOUT_JOINED
        gw = GroupWorkout.objects.create(trainer=self.trainer, title="Morning HIIT", capacity=10)
        gs = GroupWorkoutSession.objects.create(
            group_workout=gw,
            date=slot_date,
            start_time=time(18, 0),
            end_time=time(19, 0),
        )
        join_group_session(self.client_user, gs.id)
        self.assertTrue(
            Notification.objects.filter(recipient=self.trainer, notification_type=NT.GROUP_WORKOUT_JOINED).exists()
        )

        # Chat messages in both directions via REST API
        conv = Conversation.objects.create(client=self.client_user, trainer=self.trainer)
        self.api_client.force_authenticate(user=self.client_user)
        c_msg = self.api_client.post(f"/api/chat/conversations/{conv.id}/messages/", {"content": "Hi coach"})
        self.assertEqual(c_msg.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            Notification.objects.filter(recipient=self.trainer, notification_type=NT.CLIENT_MESSAGE).exists()
        )

        self.api_client.force_authenticate(user=self.trainer)
        t_msg = self.api_client.post(f"/api/chat/conversations/{conv.id}/messages/", {"content": "Hello!"})
        self.assertEqual(t_msg.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            Notification.objects.filter(recipient=self.client_user, notification_type=NT.TRAINER_MESSAGE).exists()
        )

        # AI plans approved/ready -> Client AI_WORKOUT_GENERATED & AI_DIET_GENERATED
        wp = WorkoutPlan.objects.create(trainer=self.trainer, title="Week 1 Strength")
        dp = DietPlan.objects.create(trainer=self.trainer, title="Week 1 Nutrition")
        ai_req = AIPlanRequest.objects.create(
            client=self.client_user,
            trainer=self.trainer,
            week_number=1,
            questionnaire={"goal": "strength"},
            workout_plan=wp,
            diet_plan=dp,
            status=AIPlanRequest.Status.GENERATED,
        )
        assign_ai_plans_to_client(ai_req)
        self.assertTrue(
            Notification.objects.filter(recipient=self.client_user, notification_type=NT.AI_WORKOUT_GENERATED).exists()
        )
        self.assertTrue(
            Notification.objects.filter(recipient=self.client_user, notification_type=NT.AI_DIET_GENERATED).exists()
        )

        # Session reminder (starts in 10 mins) triggers once on fetch & stays idempotent
        soon_dt = timezone.localtime(timezone.now() + timedelta(minutes=10))
        upcoming_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=soon_dt.date(),
            start_time=soon_dt.time().replace(second=0, microsecond=0),
            end_time=(soon_dt + timedelta(hours=1)).time().replace(second=0, microsecond=0),
            status=TrainerSlot.Status.BOOKED,
        )
        upcoming_ps = PersonalTrainingSession.objects.create(
            client=self.client_user,
            trainer=self.trainer,
            slot=upcoming_slot,
            date=upcoming_slot.date,
            start_time=upcoming_slot.start_time,
            end_time=upcoming_slot.end_time,
            status=PersonalTrainingSession.Status.BOOKED,
        )
        self.api_client.force_authenticate(user=self.client_user)
        self.api_client.get(reverse("notification-list"))
        self.api_client.get(reverse("notification-list"))
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.client_user,
                notification_type=NT.SESSION_REMINDER,
                related_object_id=upcoming_ps.id,
            ).count(),
            1,
        )
        upcoming_ps.refresh_from_db()
        self.assertIsNotNone(upcoming_ps.reminder_sent_at)

    def test_trainer_assignment_notifies_both_client_and_trainer(self):
        from client_management.services import assign_trainer_to_client, reassign_trainer

        assigned_client = User.objects.create_user(
            email="assign_client@fitnexa.com",
            password="Password123!",
            role=User.Role.CLIENT,
            is_verified=True,
        )
        ClientProfile.objects.create(user=assigned_client, first_name="Alex", last_name="Client", session_credits=12)
        ClientSubscription.objects.create(
            client=assigned_client,
            plan=self.premium_plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.ACTIVE,
            amount_paid=Decimal("84.00"),
        )
        second_trainer = User.objects.create_user(
            email="assign_trainer2@fitnexa.com",
            password="Password123!",
            role=User.Role.TRAINER,
            is_verified=True,
        )
        TrainerProfile.objects.create(
            user=second_trainer,
            first_name="Sam",
            last_name="Coach",
            phone="+919876543210",
            bio="Strength and conditioning specialist with years of coaching.",
            specialization=self.specialization,
            experience=4,
            approval_status=TrainerProfile.ApprovalStatus.APPROVED,
        )

        # Initial assignment notifies both client and trainer
        assignment = assign_trainer_to_client(self.admin, assigned_client, self.trainer)
        self.assertEqual(
            Notification.objects.filter(
                recipient=assigned_client,
                notification_type=NT.TRAINER_ASSIGNED,
                related_object_id=assignment.id,
            ).count(),
            1,
        )
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.trainer,
                notification_type=NT.CLIENT_ASSIGNED,
                related_object_id=assignment.id,
            ).count(),
            1,
        )

        # Updating notes for the same active trainer should not duplicate notifications
        assign_trainer_to_client(self.admin, assigned_client, self.trainer, notes="Updated note")
        self.assertEqual(
            Notification.objects.filter(
                recipient=assigned_client,
                notification_type=NT.TRAINER_ASSIGNED,
            ).count(),
            1,
        )
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.trainer,
                notification_type=NT.CLIENT_ASSIGNED,
            ).count(),
            1,
        )

        # Reassigning to a new approved trainer notifies client and new trainer
        reassign_trainer(self.admin, assigned_client.id, second_trainer.id)
        self.assertEqual(
            Notification.objects.filter(
                recipient=assigned_client,
                notification_type=NT.TRAINER_ASSIGNED,
            ).count(),
            2,
        )
        self.assertEqual(
            Notification.objects.filter(
                recipient=second_trainer,
                notification_type=NT.CLIENT_ASSIGNED,
            ).count(),
            1,
        )

    def test_celery_task_sends_session_reminders_once_using_reminder_sent_at(self):
        second_client = User.objects.create_user(
            email="notif_client2@fitnexa.com",
            password="Password123!",
            role=User.Role.CLIENT,
            is_verified=True,
        )
        ClientProfile.objects.create(user=second_client, first_name="Two", last_name="Client", session_credits=12)

        soon_dt = timezone.localtime(timezone.now() + timedelta(minutes=8))
        pt_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=soon_dt.date(),
            start_time=soon_dt.time().replace(second=0, microsecond=0),
            end_time=(soon_dt + timedelta(hours=1)).time().replace(second=0, microsecond=0),
            status=TrainerSlot.Status.BOOKED,
        )
        pt_session = PersonalTrainingSession.objects.create(
            client=self.client_user,
            trainer=self.trainer,
            slot=pt_slot,
            date=pt_slot.date,
            start_time=pt_slot.start_time,
            end_time=pt_slot.end_time,
            status=PersonalTrainingSession.Status.BOOKED,
        )

        gw = GroupWorkout.objects.create(trainer=self.trainer, title="Evening Core", capacity=10)
        gs = GroupWorkoutSession.objects.create(
            group_workout=gw,
            date=soon_dt.date(),
            start_time=soon_dt.time().replace(second=0, microsecond=0),
            end_time=(soon_dt + timedelta(hours=1)).time().replace(second=0, microsecond=0),
        )
        join_group_session(self.client_user, gs.id)
        join_group_session(second_client, gs.id)

        # First Celery sweep sends 1 PT reminder + 2 Group reminders (total 3)
        first_count = send_upcoming_session_reminders.apply().get()
        self.assertEqual(first_count, 3)

        pt_session.refresh_from_db()
        gs.refresh_from_db()
        self.assertIsNotNone(pt_session.reminder_sent_at)
        self.assertIsNotNone(gs.reminder_sent_at)

        # Second Celery sweep and REST fetch must send 0 duplicates
        second_count = send_upcoming_session_reminders.apply().get()
        self.assertEqual(second_count, 0)
        self.assertEqual(
            Notification.objects.filter(notification_type=NT.SESSION_REMINDER).count(),
            3,
        )

        # Rescheduling clears reminder_sent_at so client can be reminded at the new time
        later_dt = timezone.localtime(timezone.now() + timedelta(minutes=12))
        new_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=later_dt.date(),
            start_time=later_dt.time().replace(second=0, microsecond=0),
            end_time=(later_dt + timedelta(hours=1)).time().replace(second=0, microsecond=0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        reschedule_session(self.client_user, pt_session.id, new_slot.id)
        pt_session.refresh_from_db()
        self.assertIsNone(pt_session.reminder_sent_at)


class NotificationWebSocketTests(TransactionTestCase):
    """Verify real-time Channels WebSocket auth and push delivery for NotificationConsumer."""

    def test_websocket_notification_consumer_connects_and_receives_live_push(self):
        client_user = User.objects.create_user(
            email="ws_client@fitnexa.com",
            password="Password123!",
            role=User.Role.CLIENT,
            is_verified=True,
        )
        token = str(AccessToken.for_user(client_user))

        async def _check_ws():
            communicator = WebsocketCommunicator(
                application,
                f"/ws/notifications/?token={token}",
                headers=[
                    (b"origin", b"http://localhost"),
                ],
            )
            connected, _ = await communicator.connect()
            self.assertTrue(connected)

            from asgiref.sync import sync_to_async
            await sync_to_async(create_notification)(
                client_user,
                NT.BOOKING_CONFIRMED,
                related_object_id=42,
            )

            event = await communicator.receive_json_from(timeout=5)
            self.assertEqual(event["type"], "notification.created")
            self.assertEqual(event["notification"]["notification_type"], NT.BOOKING_CONFIRMED)
            self.assertEqual(event["unread_count"], 1)
            await communicator.disconnect()

        async_to_sync(_check_ws)()
