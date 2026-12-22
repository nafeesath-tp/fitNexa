from django.conf import settings
from django.db import models


class Notification(models.Model):
    """Shared in-app notification model used across Admin, Trainer, and Client."""

    class NotificationType(models.TextChoices):
        # Admin events
        NEW_CLIENT_REGISTERED = "NEW_CLIENT_REGISTERED", "New client registered"
        NEW_TRAINER_REGISTERED = "NEW_TRAINER_REGISTERED", "New trainer registered"
        TRAINER_ONBOARDING_SUBMITTED = "TRAINER_ONBOARDING_SUBMITTED", "Trainer onboarding submitted"
        SUBSCRIPTION_PURCHASED = "SUBSCRIPTION_PURCHASED", "New subscription purchased"
        PAYMENT_RECEIVED = "PAYMENT_RECEIVED", "Payment received"
        TRAINER_PAYOUT_REQUESTED = "TRAINER_PAYOUT_REQUESTED", "Trainer payout requested"

        # Trainer events
        SESSION_BOOKED = "SESSION_BOOKED", "New client booked session"
        SESSION_CANCELLED_BY_CLIENT = "SESSION_CANCELLED_BY_CLIENT", "Client cancelled session"
        CLIENT_MESSAGE = "CLIENT_MESSAGE", "Client sent message"
        GROUP_WORKOUT_JOINED = "GROUP_WORKOUT_JOINED", "Client joined group workout"
        TRAINER_APPROVED = "TRAINER_APPROVED", "Admin approved trainer"
        CLIENT_ASSIGNED = "CLIENT_ASSIGNED", "Admin assigned client"

        # Client events
        BOOKING_CONFIRMED = "BOOKING_CONFIRMED", "Booking confirmed"
        BOOKING_CANCELLED = "BOOKING_CANCELLED", "Booking cancelled"
        SESSION_RESCHEDULED = "SESSION_RESCHEDULED", "Session rescheduled"
        AI_WORKOUT_GENERATED = "AI_WORKOUT_GENERATED", "AI workout generated"
        AI_DIET_GENERATED = "AI_DIET_GENERATED", "AI diet generated"
        TRAINER_MESSAGE = "TRAINER_MESSAGE", "Trainer sent message"
        SUBSCRIPTION_ACTIVATED = "SUBSCRIPTION_ACTIVATED", "Subscription activated"
        SUBSCRIPTION_RENEWED = "SUBSCRIPTION_RENEWED", "Subscription renewed"
        SUBSCRIPTION_PAYMENT_FAILED = "SUBSCRIPTION_PAYMENT_FAILED", "Subscription payment failed"
        SESSION_REMINDER = "SESSION_REMINDER", "Session reminder"
        TRAINER_ASSIGNED = "TRAINER_ASSIGNED", "Admin assigned trainer"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
        db_index=True,
    )
    title = models.CharField(max_length=150)
    message = models.TextField()
    notification_type = models.CharField(
        max_length=50,
        choices=NotificationType.choices,
        db_index=True,
    )
    related_object_id = models.PositiveBigIntegerField(null=True, blank=True)
    redirect_url = models.CharField(max_length=255, blank=True, default="")
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["recipient", "is_read", "-created_at"]),
        ]

    def __str__(self):
        return f"[{self.notification_type}] -> {self.recipient_id} ({'read' if self.is_read else 'unread'})"
