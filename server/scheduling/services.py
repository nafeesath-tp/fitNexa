from datetime import timedelta, datetime
from django.utils import timezone
from django.db import transaction, IntegrityError
from .models import TrainerSchedulingSettings, TrainerAvailability, BlockedDate, TrainerSlot, PersonalTrainingSession
from client_management.models import TrainerAssignment

def generate_slots_for_trainer(trainer, start_date, end_date):
    """
    Generates bookable slots for the trainer between start_date and end_date.
    Only generates complete session_duration intervals for configured availabilities.
    Cleans up stale unbooked slots that do not match current availability or duration.
    Preserves all BOOKED slots.
    """
    try:
        settings = TrainerSchedulingSettings.objects.get(trainer=trainer)
        duration_minutes = settings.session_duration
    except TrainerSchedulingSettings.DoesNotExist:
        duration_minutes = 60

    availabilities = TrainerAvailability.objects.filter(trainer=trainer, is_available=True)
    available_days_of_week = set(availabilities.values_list('day_of_week', flat=True))

    blocked_dates = set(BlockedDate.objects.filter(
        trainer=trainer,
        date__gte=start_date,
        date__lte=end_date
    ).values_list('date', flat=True))

    current_date = start_date
    slots_created = 0

    while current_date <= end_date:
        day_of_week = current_date.weekday() # 0 = Monday, 6 = Sunday

        # If date is blocked or trainer has NO availability for this day of week:
        if current_date in blocked_dates or day_of_week not in available_days_of_week:
            # Delete any unbooked AVAILABLE slots on this date
            TrainerSlot.objects.filter(
                trainer=trainer,
                date=current_date,
                status=TrainerSlot.Status.AVAILABLE
            ).delete()
            current_date += timedelta(days=1)
            continue

        daily_availabilities = availabilities.filter(day_of_week=day_of_week)

        # Calculate exact valid slot intervals for this day
        valid_intervals = []
        for avail in daily_availabilities:
            start_dt = datetime.combine(current_date, avail.start_time)
            end_dt = datetime.combine(current_date, avail.end_time)
            current_slot_start = start_dt
            while current_slot_start + timedelta(minutes=duration_minutes) <= end_dt:
                current_slot_end = current_slot_start + timedelta(minutes=duration_minutes)
                valid_intervals.append((current_slot_start.time(), current_slot_end.time()))
                current_slot_start = current_slot_end

        valid_start_times = {st for st, et in valid_intervals}

        # Remove unbooked AVAILABLE slots on this date that don't match the valid start times
        TrainerSlot.objects.filter(
            trainer=trainer,
            date=current_date,
            status=TrainerSlot.Status.AVAILABLE
        ).exclude(start_time__in=valid_start_times).delete()

        # Update end_time on any existing slot that has the correct start_time but outdated end_time
        for s in TrainerSlot.objects.filter(trainer=trainer, date=current_date, status=TrainerSlot.Status.AVAILABLE):
            for valid_start, valid_end in valid_intervals:
                if s.start_time == valid_start and s.end_time != valid_end:
                    s.end_time = valid_end
                    s.save(update_fields=['end_time'])

        # Create missing slots for valid intervals
        for slot_start_time, slot_end_time in valid_intervals:
            try:
                obj, created = TrainerSlot.objects.get_or_create(
                    trainer=trainer,
                    date=current_date,
                    start_time=slot_start_time,
                    defaults={
                        'end_time': slot_end_time,
                        'status': TrainerSlot.Status.AVAILABLE
                    }
                )
                if created:
                    slots_created += 1
            except IntegrityError:
                pass

        current_date += timedelta(days=1)

    return slots_created


def block_date_and_slots(trainer, date, reason=""):
    """
    Blocks a specific date for a trainer and updates all their AVAILABLE slots
    on that date to BLOCKED. BOOKED slots are not affected.
    """
    blocked_date, created = BlockedDate.objects.get_or_create(
        trainer=trainer,
        date=date,
        defaults={'reason': reason}
    )

    # Update existing available slots to blocked
    slots_blocked = TrainerSlot.objects.filter(
        trainer=trainer,
        date=date,
        status=TrainerSlot.Status.AVAILABLE
    ).update(status=TrainerSlot.Status.BLOCKED)

    return blocked_date, slots_blocked


def unblock_date_and_slots(trainer, date):
    """
    Removes a BlockedDate and reverts BLOCKED slots to AVAILABLE on that date.
    """
    BlockedDate.objects.filter(trainer=trainer, date=date).delete()

    slots_unblocked = TrainerSlot.objects.filter(
        trainer=trainer,
        date=date,
        status=TrainerSlot.Status.BLOCKED
    ).update(status=TrainerSlot.Status.AVAILABLE)
    
    return slots_unblocked


# ── Booking Services (Module 13) ─────────────────────────────────────────────

def _get_slot_end_datetime(slot):
    """Return timezone-aware end datetime for a TrainerSlot."""
    current_tz = timezone.get_current_timezone()
    end_dt = datetime.combine(slot.date, slot.end_time)
    if timezone.is_naive(end_dt):
        end_dt = timezone.make_aware(end_dt, current_tz)
    return end_dt

COUNTABLE_SESSION_STATUSES = (
    PersonalTrainingSession.Status.BOOKED,
    PersonalTrainingSession.Status.RESCHEDULED,
    PersonalTrainingSession.Status.COMPLETED,
)

def _verify_assignment(client, trainer):
    if not TrainerAssignment.objects.filter(client=client, trainer=trainer, is_active=True).exists():
        raise ValueError("You do not have an active assignment with this trainer.")

def _verify_no_overlap(client, date, start_time, end_time, exclude_session_id=None):
    overlapping = PersonalTrainingSession.objects.filter(
        client=client,
        date=date,
        status__in=[PersonalTrainingSession.Status.BOOKED, PersonalTrainingSession.Status.RESCHEDULED],
        start_time__lt=end_time,
        end_time__gt=start_time
    )
    if exclude_session_id:
        overlapping = overlapping.exclude(id=exclude_session_id)
    if overlapping.exists():
        raise ValueError("You already have a session booked during this time.")

def _verify_daily_limit(client, date, exclude_session_id=None):
    """Ensure a client cannot have more than one booked, rescheduled, or completed session on the same date."""
    same_day_sessions = PersonalTrainingSession.objects.filter(
        client=client,
        date=date,
        status__in=COUNTABLE_SESSION_STATUSES,
    )
    if exclude_session_id:
        same_day_sessions = same_day_sessions.exclude(id=exclude_session_id)
    if same_day_sessions.exists():
        raise ValueError(
            "You already have a session booked or completed for this date. Only 1 session per day is allowed."
        )

def book_session(client, slot_id, notes=""):
    with transaction.atomic():
        from client.models import ClientProfile
        profile = ClientProfile.objects.select_for_update().get(user=client)

        try:
            slot = TrainerSlot.objects.select_for_update().get(id=slot_id)
        except TrainerSlot.DoesNotExist:
            raise ValueError("Slot not found.")
            
        if slot.status != TrainerSlot.Status.AVAILABLE:
            raise ValueError("This slot is no longer available.")

        if timezone.now() >= _get_slot_end_datetime(slot):
            raise ValueError("This slot time has already passed.")

        _verify_assignment(client, slot.trainer)
        _verify_no_overlap(client, slot.date, slot.start_time, slot.end_time)
        _verify_daily_limit(client, slot.date)

        # Verify active, unexpired Premium subscription before booking
        from subscriptions.models import ClientSubscription, SubscriptionPlan
        from django.db.models import Q
        active_sub = (
            ClientSubscription.objects
            .select_related("plan")
            .filter(
                client=client,
                payment_status=ClientSubscription.PaymentStatus.ACTIVE,
                plan__name=SubscriptionPlan.PlanName.PREMIUM,
            )
            .filter(
                Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
            )
            .first()
        )
        if not active_sub:
            raise ValueError("An active, unexpired Premium subscription is required to book personal training sessions.")

        # Release any due 28-day period credits on yearly subscriptions
        from payments.services import check_and_allocate_period_credits, record_session_credit_consumption
        check_and_allocate_period_credits(client)

        profile.refresh_from_db()
        if profile.session_credits <= 0:
            raise ValueError("You do not have any session credits available.")
            
        # Check weekly limit (max 4 per week)
        target_year, target_week, _ = slot.date.isocalendar()
        weekly_sessions_count = PersonalTrainingSession.objects.filter(
            client=client,
            date__iso_year=target_year,
            date__week=target_week,
            status__in=COUNTABLE_SESSION_STATUSES
        ).count()
        
        if weekly_sessions_count >= 4:
            raise ValueError("You can only book up to 4 sessions per week.")

        session = PersonalTrainingSession.objects.create(
            client=client,
            trainer=slot.trainer,
            slot=slot,
            date=slot.date,
            start_time=slot.start_time,
            end_time=slot.end_time,
            notes=notes,
            status=PersonalTrainingSession.Status.BOOKED
        )
        
        slot.status = TrainerSlot.Status.BOOKED
        slot.save(update_fields=['status'])

        # Deduct credit and record in SubscriptionCreditLedger atomically
        profile.session_credits -= 1
        profile.save(update_fields=['session_credits'])
        record_session_credit_consumption(client=client, session=session, session_type="PERSONAL")

        from notifications.models import Notification
        from notifications.services import create_notification
        create_notification(
            recipient=session.trainer,
            notification_type=Notification.NotificationType.SESSION_BOOKED,
            related_object_id=session.id,
        )
        create_notification(
            recipient=session.client,
            notification_type=Notification.NotificationType.BOOKING_CONFIRMED,
            related_object_id=session.id,
        )

        return session

def reschedule_session(client, session_id, new_slot_id):
    with transaction.atomic():
        try:
            session = PersonalTrainingSession.objects.select_for_update().get(id=session_id, client=client)
        except PersonalTrainingSession.DoesNotExist:
            raise ValueError("Session not found.")
            
        if session.status not in [PersonalTrainingSession.Status.BOOKED, PersonalTrainingSession.Status.RESCHEDULED]:
            raise ValueError("Cannot reschedule this session.")
            
        try:
            new_slot = TrainerSlot.objects.select_for_update().get(id=new_slot_id)
        except TrainerSlot.DoesNotExist:
            raise ValueError("New slot not found.")
            
        if new_slot.status != TrainerSlot.Status.AVAILABLE:
            raise ValueError("New slot is no longer available.")

        if timezone.now() >= _get_slot_end_datetime(new_slot):
            raise ValueError("This slot time has already passed.")

        if session.trainer != new_slot.trainer:
            raise ValueError("Cannot reschedule with a different trainer through this endpoint.")

        _verify_no_overlap(client, new_slot.date, new_slot.start_time, new_slot.end_time, exclude_session_id=session.id)
        _verify_daily_limit(client, new_slot.date, exclude_session_id=session.id)

        old_slot = session.slot
        
        # Free old slot
        old_slot.status = TrainerSlot.Status.AVAILABLE
        old_slot.save(update_fields=['status'])
        
        # Book new slot
        new_slot.status = TrainerSlot.Status.BOOKED
        new_slot.save(update_fields=['status'])
        
        # Update session
        session.slot = new_slot
        session.date = new_slot.date
        session.start_time = new_slot.start_time
        session.end_time = new_slot.end_time
        session.status = PersonalTrainingSession.Status.RESCHEDULED
        session.reminder_sent_at = None
        session.save()

        from notifications.models import Notification
        from notifications.services import create_notification
        create_notification(
            recipient=session.client,
            notification_type=Notification.NotificationType.SESSION_RESCHEDULED,
            related_object_id=session.id,
        )
        
        return session

def cancel_session(user, session_id, is_trainer=False):
    with transaction.atomic():
        filters = {'id': session_id}
        if is_trainer:
            filters['trainer'] = user
        else:
            filters['client'] = user
            
        try:
            session = PersonalTrainingSession.objects.select_for_update().get(**filters)
        except PersonalTrainingSession.DoesNotExist:
            raise ValueError("Session not found.")
            
        if session.status not in [PersonalTrainingSession.Status.BOOKED, PersonalTrainingSession.Status.RESCHEDULED]:
            raise ValueError("Session is not active.")
            
        slot = session.slot
        slot.status = TrainerSlot.Status.AVAILABLE
        slot.save(update_fields=['status'])
        
        session.status = PersonalTrainingSession.Status.CANCELLED
        session.save(update_fields=['status'])
        
        now = timezone.now()
        session_start_dt = datetime.combine(session.date, session.start_time)
        if timezone.is_aware(now):
            session_start_dt = timezone.make_aware(session_start_dt, timezone.get_current_timezone())

        is_early_cancellation = (now < session_start_dt)

        from payments.services import (
            record_session_credit_restoration,
            process_personal_session_late_cancellation,
        )

        if is_trainer or is_early_cancellation:
            # Refund credit and record in SubscriptionCreditLedger atomically
            profile = session.client.client_profile
            profile.session_credits += 1
            profile.save(update_fields=['session_credits'])
            reason = (
                f"Session #{session.id} cancelled by trainer {user.email}"
                if is_trainer
                else f"Early cancellation for Session #{session.id}"
            )
            record_session_credit_restoration(client=session.client, session=session, session_type="PERSONAL", reason=reason)
        else:
            # Late cancellation: credit is consumed, trainer receives 80% share
            process_personal_session_late_cancellation(session)

        from notifications.models import Notification
        from notifications.services import create_notification
        create_notification(
            recipient=session.client,
            notification_type=Notification.NotificationType.BOOKING_CANCELLED,
            related_object_id=session.id,
        )
        if not is_trainer:
            create_notification(
                recipient=session.trainer,
                notification_type=Notification.NotificationType.SESSION_CANCELLED_BY_CLIENT,
                related_object_id=session.id,
            )

        return session

def complete_session(trainer, session_id):
    with transaction.atomic():
        try:
            session = PersonalTrainingSession.objects.select_for_update().get(id=session_id, trainer=trainer)
        except PersonalTrainingSession.DoesNotExist:
            raise ValueError("Session not found.")
            
        if session.status not in [PersonalTrainingSession.Status.BOOKED, PersonalTrainingSession.Status.RESCHEDULED]:
            raise ValueError("Only active sessions can be marked as completed.")
            
        session.status = PersonalTrainingSession.Status.COMPLETED
        session.completed_at = timezone.now()
        session.save(update_fields=['status', 'completed_at'])

        from payments.services import process_personal_session_completion
        process_personal_session_completion(session)
        
        return session

def record_client_no_show(trainer, session_id):
    """
    Phase 3: Trainer records client no-show.
    Slot is freed, credit is consumed, and trainer receives 80% compensation.
    Cannot mark a future session as no-show.
    """
    with transaction.atomic():
        try:
            session = PersonalTrainingSession.objects.select_for_update().get(id=session_id, trainer=trainer)
        except PersonalTrainingSession.DoesNotExist:
            raise ValueError("Session not found.")

        if session.status not in [PersonalTrainingSession.Status.BOOKED, PersonalTrainingSession.Status.RESCHEDULED]:
            raise ValueError("Session is not active.")

        now = timezone.now()
        from datetime import datetime
        session_start_dt = datetime.combine(session.date, session.start_time)
        if timezone.is_aware(now):
            session_start_dt = timezone.make_aware(session_start_dt, timezone.get_current_timezone())

        if now < session_start_dt:
            raise ValueError("Cannot mark a future session as no-show.")

        slot = session.slot

        if slot:
            slot.status = TrainerSlot.Status.AVAILABLE
            slot.save(update_fields=['status'])

        session.status = PersonalTrainingSession.Status.NO_SHOW
        session.notes = (session.notes + " Client marked as no-show.").strip()
        session.save(update_fields=['status', 'notes'])

        from payments.services import process_personal_session_no_show
        process_personal_session_no_show(session)

        return session

