from datetime import datetime, timedelta
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Notification
from .serializers import NotificationSerializer

logger = logging.getLogger(__name__)
User = get_user_model()
NT = Notification.NotificationType

NOTIFICATION_DEFINITIONS = {
    # Admin
    NT.NEW_CLIENT_REGISTERED: (
        "New Client Registered",
        "A new client has registered.",
        "/admin/clients",
    ),
    NT.NEW_TRAINER_REGISTERED: (
        "New Trainer Registered",
        "A new trainer has registered.",
        "/admin/trainers",
    ),
    NT.TRAINER_ONBOARDING_SUBMITTED: (
        "Trainer Onboarding Submitted",
        "A trainer has submitted their profile for review.",
        "/admin/trainers",
    ),
    NT.SUBSCRIPTION_PURCHASED: (
        "New Subscription Purchased",
        "A client purchased a subscription.",
        "/admin/subscriptions",
    ),
    NT.PAYMENT_RECEIVED: (
        "Payment Received",
        "A new payment has been received.",
        "/admin/finance",
    ),
    NT.TRAINER_PAYOUT_REQUESTED: (
        "Payout Requested",
        "A trainer has requested a payout.",
        "/admin/finance",
    ),
    # Trainer
    NT.SESSION_BOOKED: (
        "New Session Booked",
        "A client booked a personal session.",
        "/trainer/sessions",
    ),
    NT.SESSION_CANCELLED_BY_CLIENT: (
        "Session Cancelled",
        "A client cancelled a session.",
        "/trainer/sessions",
    ),
    NT.CLIENT_MESSAGE: (
        "New Message",
        "You have received a new message.",
        "/trainer/chat",
    ),
    NT.GROUP_WORKOUT_JOINED: (
        "New Group Participant",
        "A new participant joined your group.",
        "/trainer/group-workouts",
    ),
    NT.TRAINER_APPROVED: (
        "Account Approved",
        "Your trainer account has been approved.",
        "/trainer/home",
    ),
    NT.CLIENT_ASSIGNED: (
        "New Client Assigned",
        "A new client has been assigned to you.",
        "/trainer/clients",
    ),
    # Client
    NT.BOOKING_CONFIRMED: (
        "Booking Confirmed",
        "Your personal session is confirmed.",
        "/client/booking",
    ),
    NT.BOOKING_CANCELLED: (
        "Booking Cancelled",
        "Your session has been cancelled.",
        "/client/booking",
    ),
    NT.SESSION_RESCHEDULED: (
        "Session Rescheduled",
        "Your session has been rescheduled.",
        "/client/booking",
    ),
    NT.AI_WORKOUT_GENERATED: (
        "Workout Plan Ready",
        "Your workout plan is ready.",
        "/client/my-workout",
    ),
    NT.AI_DIET_GENERATED: (
        "Diet Plan Ready",
        "Your diet plan is ready.",
        "/client/my-diet",
    ),
    NT.TRAINER_MESSAGE: (
        "New Message",
        "You have received a new message.",
        "/client/chat",
    ),
    NT.SUBSCRIPTION_ACTIVATED: (
        "Subscription Activated",
        "Your subscription is now active.",
        "/client/plans",
    ),
    NT.SUBSCRIPTION_RENEWED: (
        "Subscription Renewed",
        "Your subscription has renewed for the new billing period.",
        "/client/subscription-history",
    ),
    NT.SUBSCRIPTION_PAYMENT_FAILED: (
        "Subscription Payment Failed",
        "We could not process your recurring subscription payment. Please update your payment details.",
        "/client/subscription-history",
    ),
    NT.SESSION_REMINDER: (
        "Session Reminder",
        "Your training session starts soon.",
        "/client/booking",
    ),
    NT.TRAINER_ASSIGNED: (
        "Trainer Assigned",
        "A trainer has been assigned to you.",
        "/client/dashboard",
    ),
}


def notification_group_name(user_id: int) -> str:
    return f"notifications_{user_id}"


def _broadcast_notification(notification_id: int) -> None:
    try:
        notif = Notification.objects.select_related("recipient").filter(id=notification_id).first()
        if not notif:
            return
        channel_layer = get_channel_layer()
        if not channel_layer:
            return
        unread_count = Notification.objects.filter(recipient=notif.recipient, is_read=False).count()
        payload = NotificationSerializer(notif).data
        async_to_sync(channel_layer.group_send)(
            notification_group_name(notif.recipient_id),
            {
                "type": "notification_created",
                "notification": payload,
                "unread_count": unread_count,
            },
        )
    except Exception as exc:
        logger.debug("WebSocket notification push skipped: %s", exc)


def _broadcast_read_sync(user_id: int, notification_id=None) -> None:
    try:
        channel_layer = get_channel_layer()
        if not channel_layer:
            return
        unread_count = Notification.objects.filter(recipient_id=user_id, is_read=False).count()
        async_to_sync(channel_layer.group_send)(
            notification_group_name(user_id),
            {
                "type": "notification_read_sync",
                "notification_id": notification_id,
                "unread_count": unread_count,
            },
        )
    except Exception as exc:
        logger.debug("WebSocket read sync skipped: %s", exc)


def create_notification(
    recipient,
    notification_type: str,
    *,
    title: str = None,
    message: str = None,
    related_object_id: int = None,
    redirect_url: str = None,
) -> Notification | None:
    """Create a notification row and push it over WebSocket after DB commit."""
    if not recipient or not getattr(recipient, "id", None):
        return None

    default_title, default_msg, default_url = NOTIFICATION_DEFINITIONS.get(
        notification_type,
        ("Notification", "", ""),
    )

    notification = Notification.objects.create(
        recipient=recipient,
        title=title or default_title,
        message=message or default_msg,
        notification_type=notification_type,
        related_object_id=related_object_id,
        redirect_url=default_url if redirect_url is None else redirect_url,
    )

    notif_id = notification.id
    transaction.on_commit(lambda: _broadcast_notification(notif_id))
    return notification


def notify_admins(
    notification_type: str,
    *,
    title: str = None,
    message: str = None,
    related_object_id: int = None,
    redirect_url: str = None,
) -> list[Notification]:
    admins = User.objects.filter(
        Q(role=User.Role.ADMIN) | Q(is_superuser=True),
        is_active=True,
    ).distinct()
    created = []
    for admin_user in admins:
        notif = create_notification(
            recipient=admin_user,
            notification_type=notification_type,
            title=title,
            message=message,
            related_object_id=related_object_id,
            redirect_url=redirect_url,
        )
        if notif:
            created.append(notif)
    return created


def notify_chat_message(conversation, sender, message_id: int = None) -> Notification | None:
    if not conversation or not sender:
        return None
    if sender.id == conversation.client_id:
        return create_notification(
            recipient=conversation.trainer,
            notification_type=NT.CLIENT_MESSAGE,
            related_object_id=message_id,
        )
    if sender.id == conversation.trainer_id:
        return create_notification(
            recipient=conversation.client,
            notification_type=NT.TRAINER_MESSAGE,
            related_object_id=message_id,
        )
    return None


def _combine_aware(session_date, session_time):
    dt = datetime.combine(session_date, session_time)
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def ensure_upcoming_session_reminders(user=None, window_minutes: int = 15) -> list[Notification]:
    """
    Check upcoming Personal Training and Group Workout sessions starting within
    `window_minutes` and atomically claim `reminder_sent_at` so each reminder is
    sent strictly once (callable both by Celery Beat with user=None and on-demand).
    """
    if user is not None:
        if not getattr(user, "is_authenticated", False) or getattr(user, "role", None) != "CLIENT":
            return []

    now = timezone.now()
    window_end = now + timedelta(minutes=window_minutes)
    local_today = timezone.localdate(now)
    candidate_dates = [local_today, local_today + timedelta(days=1)]
    created = []

    from scheduling.models import PersonalTrainingSession
    pt_qs = PersonalTrainingSession.objects.select_related("client").filter(
        date__in=candidate_dates,
        status__in=[
            PersonalTrainingSession.Status.BOOKED,
            PersonalTrainingSession.Status.RESCHEDULED,
        ],
        reminder_sent_at__isnull=True,
    )
    if user is not None:
        pt_qs = pt_qs.filter(client=user)

    for session in pt_qs:
        start_dt = _combine_aware(session.date, session.start_time)
        if now <= start_dt <= window_end:
            claimed = PersonalTrainingSession.objects.filter(
                id=session.id,
                reminder_sent_at__isnull=True,
            ).update(reminder_sent_at=now)
            if claimed:
                notif = create_notification(
                    recipient=session.client,
                    notification_type=NT.SESSION_REMINDER,
                    related_object_id=session.id,
                    redirect_url="/client/booking",
                )
                if notif:
                    created.append(notif)

    from group_workouts.models import GroupWorkoutParticipant, GroupWorkoutSession
    gw_qs = GroupWorkoutSession.objects.filter(
        date__in=candidate_dates,
        status=GroupWorkoutSession.Status.SCHEDULED,
        reminder_sent_at__isnull=True,
    )
    if user is not None:
        gw_qs = gw_qs.filter(
            participants__client=user,
            participants__status=GroupWorkoutParticipant.Status.JOINED,
        ).distinct()

    for gs in gw_qs:
        start_dt = _combine_aware(gs.date, gs.start_time)
        if now <= start_dt <= window_end:
            claimed = GroupWorkoutSession.objects.filter(
                id=gs.id,
                reminder_sent_at__isnull=True,
            ).update(reminder_sent_at=now)
            if claimed:
                participants = GroupWorkoutParticipant.objects.select_related("client").filter(
                    session=gs,
                    status=GroupWorkoutParticipant.Status.JOINED,
                )
                for participant in participants:
                    notif = create_notification(
                        recipient=participant.client,
                        notification_type=NT.SESSION_REMINDER,
                        related_object_id=gs.id,
                        redirect_url="/client/group-workouts",
                    )
                    if notif:
                        created.append(notif)

    return created
