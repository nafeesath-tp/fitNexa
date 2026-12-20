from celery import shared_task
from .services import ensure_upcoming_session_reminders


@shared_task(name="notifications.tasks.send_upcoming_session_reminders")
def send_upcoming_session_reminders(window_minutes: int = 15):
    """
    Periodic Celery task to check upcoming Personal Training and Group Workout sessions
    starting within `window_minutes` and send each client reminder at most once.
    """
    created = ensure_upcoming_session_reminders(user=None, window_minutes=window_minutes)
    return len(created)
