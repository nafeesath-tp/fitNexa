from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User
from client.models import ClientProfile
from client_management.models import TrainerAssignment
from payments.models import SubscriptionCreditLedger
from scheduling.models import PersonalTrainingSession, TrainerAvailability, TrainerSlot
from subscriptions.models import ClientSubscription, SubscriptionPlan


class TrainerSlotDestroyTests(TestCase):
    """Ensure trainers can delete unbooked slots even with past inactive sessions."""

    def setUp(self):
        self.api_client = APIClient()
        self.trainer = User.objects.create_user(
            email="trainer_slot_test@fitnexa.com",
            password="TestPassword123!",
            role=User.Role.TRAINER,
        )
        self.client_user = User.objects.create_user(
            email="client_slot_test@fitnexa.com",
            password="TestPassword123!",
            role=User.Role.CLIENT,
        )
        self.api_client.force_authenticate(user=self.trainer)

    def test_delete_available_slot_with_cancelled_session_succeeds(self):
        slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=date(2026, 12, 15),
            start_time=time(13, 25),
            end_time=time(14, 10),
            status=TrainerSlot.Status.AVAILABLE,
        )
        session = PersonalTrainingSession.objects.create(
            client=self.client_user,
            trainer=self.trainer,
            slot=slot,
            date=slot.date,
            start_time=slot.start_time,
            end_time=slot.end_time,
            status=PersonalTrainingSession.Status.CANCELLED,
        )

        url = reverse("trainer-slot-delete", kwargs={"pk": slot.id})
        response = self.api_client.delete(url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(TrainerSlot.objects.filter(id=slot.id).exists())
        session.refresh_from_db()
        self.assertIsNone(session.slot)

    def test_delete_booked_slot_is_rejected(self):
        slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=date(2026, 12, 16),
            start_time=time(10, 0),
            end_time=time(10, 45),
            status=TrainerSlot.Status.BOOKED,
        )
        PersonalTrainingSession.objects.create(
            client=self.client_user,
            trainer=self.trainer,
            slot=slot,
            date=slot.date,
            start_time=slot.start_time,
            end_time=slot.end_time,
            status=PersonalTrainingSession.Status.BOOKED,
        )

        url = reverse("trainer-slot-delete", kwargs={"pk": slot.id})
        response = self.api_client.delete(url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(TrainerSlot.objects.filter(id=slot.id).exists())


class ClientSlotBookingTimeTests(TestCase):
    """
    Slots remain bookable until their end_time (e.g. 09:00-10:00 stays bookable
    at 08:59, 09:00, 09:30, 09:59 and is rejected once current time >= 10:00).
    """

    def setUp(self):
        self.api_client = APIClient()
        self.trainer = User.objects.create_user(
            email="trainer_time_test@fitnexa.com",
            password="TestPassword123!",
            role=User.Role.TRAINER,
        )
        self.client_user = User.objects.create_user(
            email="client_time_test@fitnexa.com",
            password="TestPassword123!",
            role=User.Role.CLIENT,
        )
        ClientProfile.objects.create(
            user=self.client_user,
            first_name="Time",
            last_name="Client",
            session_credits=12,
        )
        TrainerAssignment.objects.create(
            client=self.client_user,
            trainer=self.trainer,
            is_active=True,
        )
        plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanName.PREMIUM,
            price_monthly=Decimal("3000.00"),
            price_yearly=Decimal("36000.00"),
            features=["12 1-on-1 Sessions"],
            is_active=True,
        )
        self.slot_date = date(2026, 12, 18)
        tz = timezone.get_current_timezone()
        base_now = timezone.make_aware(datetime.combine(self.slot_date, time(8, 0)), tz)
        sub = ClientSubscription.objects.create(
            client=self.client_user,
            plan=plan,
            billing_cycle=ClientSubscription.BillingCycle.MONTHLY,
            payment_status=ClientSubscription.PaymentStatus.ACTIVE,
            amount_paid=Decimal("3000.00"),
            started_at=base_now - timedelta(days=1),
            expires_at=base_now + timedelta(days=27),
        )
        SubscriptionCreditLedger.objects.create(
            client=self.client_user,
            subscription=sub,
            credit_type=SubscriptionCreditLedger.CreditType.PERSONAL_TRAINING,
            action=SubscriptionCreditLedger.Action.ALLOCATED,
            amount=12,
            period_number=1,
            balance_after=12,
            reason="Test grant",
            idempotency_key=f"SUB_{sub.id}_PERIOD_1_GRANT",
        )
        self.api_client.force_authenticate(user=self.client_user)
        self.book_url = reverse("client-book-session")

    def _aware(self, hour, minute):
        return timezone.make_aware(
            datetime.combine(self.slot_date, time(hour, minute)),
            timezone.get_current_timezone(),
        )

    def test_slot_bookable_until_end_time_and_rejected_at_end_time(self):
        # 8:59, 9:00, 9:30, 9:59 should all succeed on 9:00-10:00 slots
        for idx, (h, m) in enumerate([(8, 59), (9, 0), (9, 30), (9, 59)]):
            slot = TrainerSlot.objects.create(
                trainer=self.trainer,
                date=self.slot_date + timedelta(days=idx),
                start_time=time(9, 0),
                end_time=time(10, 0),
                status=TrainerSlot.Status.AVAILABLE,
            )
            mock_now = timezone.make_aware(
                datetime.combine(slot.date, time(h, m)),
                timezone.get_current_timezone(),
            )
            with patch("scheduling.services.timezone.now", return_value=mock_now):
                res = self.api_client.post(self.book_url, {"slot_id": slot.id}, format="json")
            self.assertEqual(res.status_code, status.HTTP_201_CREATED, f"Expected 201 at {h:02d}:{m:02d}, got {res.data}")

        # 10:00 exact (slot end_time) must be rejected
        expired_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date + timedelta(days=10),
            start_time=time(9, 0),
            end_time=time(10, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        mock_end = timezone.make_aware(
            datetime.combine(expired_slot.date, time(10, 0)),
            timezone.get_current_timezone(),
        )
        with patch("scheduling.services.timezone.now", return_value=mock_end):
            res = self.api_client.post(self.book_url, {"slot_id": expired_slot.id}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        expired_slot.refresh_from_db()
        self.assertEqual(expired_slot.status, TrainerSlot.Status.AVAILABLE)

    def test_reschedule_to_ended_slot_is_rejected(self):
        active_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date,
            start_time=time(11, 0),
            end_time=time(12, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        ended_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date,
            start_time=time(9, 0),
            end_time=time(10, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        with patch("scheduling.services.timezone.now", return_value=self._aware(9, 30)):
            book_res = self.api_client.post(self.book_url, {"slot_id": active_slot.id}, format="json")
        self.assertEqual(book_res.status_code, status.HTTP_201_CREATED)
        session_id = book_res.data["id"]

        reschedule_url = reverse("client-session-reschedule", kwargs={"pk": session_id})
        with patch("scheduling.services.timezone.now", return_value=self._aware(10, 0)):
            res = self.api_client.patch(reschedule_url, {"new_slot_id": ended_slot.id}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_client_cannot_book_second_session_same_day_even_after_completion(self):
        morning_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date,
            start_time=time(9, 0),
            end_time=time(10, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        afternoon_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date,
            start_time=time(14, 0),
            end_time=time(15, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        evening_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date,
            start_time=time(16, 0),
            end_time=time(17, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )

        # Book first slot on this date
        with patch("scheduling.services.timezone.now", return_value=self._aware(8, 30)):
            res = self.api_client.post(self.book_url, {"slot_id": morning_slot.id}, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        session = PersonalTrainingSession.objects.get(id=res.data["id"])

        # Same client cannot book another slot on the same date while BOOKED
        with patch("scheduling.services.timezone.now", return_value=self._aware(8, 35)):
            dup_res = self.api_client.post(self.book_url, {"slot_id": afternoon_slot.id}, format="json")
        self.assertEqual(dup_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("1 session per day", dup_res.data["detail"])

        # Rescheduling that same active session to another time on the same date stays allowed
        reschedule_url = reverse("client-session-reschedule", kwargs={"pk": session.id})
        with patch("scheduling.services.timezone.now", return_value=self._aware(8, 40)):
            resched_res = self.api_client.patch(reschedule_url, {"new_slot_id": afternoon_slot.id}, format="json")
        self.assertEqual(resched_res.status_code, status.HTTP_200_OK)

        # Complete the session; booking another time on the same date must still be blocked
        session.status = PersonalTrainingSession.Status.COMPLETED
        session.save(update_fields=["status"])
        with patch("scheduling.services.timezone.now", return_value=self._aware(15, 5)):
            after_comp_res = self.api_client.post(self.book_url, {"slot_id": evening_slot.id}, format="json")
        self.assertEqual(after_comp_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Rescheduling a session from another date onto a date with a completed session is also blocked
        next_day_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date + timedelta(days=1),
            start_time=time(10, 0),
            end_time=time(11, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        with patch("scheduling.services.timezone.now", return_value=self._aware(15, 10)):
            next_day_res = self.api_client.post(self.book_url, {"slot_id": next_day_slot.id}, format="json")
        self.assertEqual(next_day_res.status_code, status.HTTP_201_CREATED)

        other_resched_url = reverse("client-session-reschedule", kwargs={"pk": next_day_res.data["id"]})
        with patch("scheduling.services.timezone.now", return_value=self._aware(15, 15)):
            blocked_resched = self.api_client.patch(other_resched_url, {"new_slot_id": evening_slot.id}, format="json")
        self.assertEqual(blocked_resched.status_code, status.HTTP_400_BAD_REQUEST)

    def test_client_can_rebook_same_day_after_cancellation(self):
        first_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date,
            start_time=time(10, 0),
            end_time=time(11, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        later_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date,
            start_time=time(15, 0),
            end_time=time(16, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        with patch("scheduling.services.timezone.now", return_value=self._aware(8, 30)):
            res = self.api_client.post(self.book_url, {"slot_id": first_slot.id}, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)

        cancel_url = reverse("client-session-cancel", kwargs={"pk": res.data["id"]})
        with patch("scheduling.services.timezone.now", return_value=self._aware(8, 45)):
            cancel_res = self.api_client.patch(cancel_url, format="json")
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)

        with patch("scheduling.services.timezone.now", return_value=self._aware(8, 50)):
            rebook_res = self.api_client.post(self.book_url, {"slot_id": later_slot.id}, format="json")
        self.assertEqual(rebook_res.status_code, status.HTTP_201_CREATED)

    def test_trainer_slots_list_reports_completed_session_status(self):
        slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=self.slot_date,
            start_time=time(12, 0),
            end_time=time(13, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        # An old cancelled session on the same slot should not leak session_status while AVAILABLE
        PersonalTrainingSession.objects.create(
            client=self.client_user,
            trainer=self.trainer,
            slot=slot,
            date=slot.date,
            start_time=slot.start_time,
            end_time=slot.end_time,
            status=PersonalTrainingSession.Status.CANCELLED,
        )

        trainer_api = APIClient()
        trainer_api.force_authenticate(user=self.trainer)
        slots_url = reverse("trainer-slots-list")

        avail_res = trainer_api.get(slots_url)
        self.assertEqual(avail_res.status_code, status.HTTP_200_OK)
        self.assertIsNone(avail_res.data[0]["session_status"])

        with patch("scheduling.services.timezone.now", return_value=self._aware(11, 30)):
            book_res = self.api_client.post(self.book_url, {"slot_id": slot.id}, format="json")
        self.assertEqual(book_res.status_code, status.HTTP_201_CREATED)

        booked_res = trainer_api.get(slots_url)
        self.assertEqual(booked_res.data[0]["status"], TrainerSlot.Status.BOOKED)
        self.assertEqual(booked_res.data[0]["session_status"], PersonalTrainingSession.Status.BOOKED)

        PersonalTrainingSession.objects.filter(id=book_res.data["id"]).update(
            status=PersonalTrainingSession.Status.COMPLETED
        )
        completed_res = trainer_api.get(slots_url)
        self.assertEqual(completed_res.data[0]["status"], TrainerSlot.Status.BOOKED)
        self.assertEqual(completed_res.data[0]["session_status"], PersonalTrainingSession.Status.COMPLETED)


class TrainerAvailabilityDeleteSyncTests(TestCase):
    """Ensure deleting a weekly availability rule removes only matching unbooked future slots."""

    def setUp(self):
        self.api_client = APIClient()
        self.trainer = User.objects.create_user(
            email="avail_delete_trainer@fitnexa.com",
            password="TestPassword123!",
            role=User.Role.TRAINER,
        )
        self.api_client.force_authenticate(user=self.trainer)

    def test_deleting_sole_day_template_removes_unbooked_slots_across_all_dates_preserving_booked(self):
        today = timezone.localdate()
        # Next two Saturdays (weekday == 5)
        days_until_sat = (5 - today.weekday()) % 7
        sat1 = today + timedelta(days=days_until_sat)
        sat2 = sat1 + timedelta(days=7)

        avail = TrainerAvailability.objects.create(
            trainer=self.trainer,
            day_of_week=5,
            start_time=time(9, 0),
            end_time=time(12, 0),
            is_available=True,
        )
        booked_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=sat1,
            start_time=time(9, 0),
            end_time=time(10, 0),
            status=TrainerSlot.Status.BOOKED,
        )
        avail_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=sat2,
            start_time=time(10, 0),
            end_time=time(11, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        blocked_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=sat2,
            start_time=time(11, 0),
            end_time=time(12, 0),
            status=TrainerSlot.Status.BLOCKED,
        )

        url = reverse("trainer-availability-detail", kwargs={"pk": avail.id})
        res = self.api_client.delete(url)
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)

        self.assertTrue(TrainerSlot.objects.filter(id=booked_slot.id).exists())
        self.assertFalse(TrainerSlot.objects.filter(id=avail_slot.id).exists())
        self.assertFalse(TrainerSlot.objects.filter(id=blocked_slot.id).exists())

    def test_deleting_one_of_two_same_day_windows_keeps_other_window_slots(self):
        today = timezone.localdate()
        days_until_mon = (0 - today.weekday()) % 7
        mon = today + timedelta(days=days_until_mon)

        morning_avail = TrainerAvailability.objects.create(
            trainer=self.trainer,
            day_of_week=0,
            start_time=time(9, 0),
            end_time=time(11, 0),
            is_available=True,
        )
        evening_avail = TrainerAvailability.objects.create(
            trainer=self.trainer,
            day_of_week=0,
            start_time=time(16, 0),
            end_time=time(18, 0),
            is_available=True,
        )

        morning_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=mon,
            start_time=time(9, 0),
            end_time=time(10, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )
        evening_slot = TrainerSlot.objects.create(
            trainer=self.trainer,
            date=mon,
            start_time=time(16, 0),
            end_time=time(17, 0),
            status=TrainerSlot.Status.AVAILABLE,
        )

        url = reverse("trainer-availability-detail", kwargs={"pk": morning_avail.id})
        res = self.api_client.delete(url)
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)

        self.assertFalse(TrainerSlot.objects.filter(id=morning_slot.id).exists())
        self.assertTrue(TrainerSlot.objects.filter(id=evening_slot.id).exists())
        self.assertTrue(TrainerAvailability.objects.filter(id=evening_avail.id).exists())

