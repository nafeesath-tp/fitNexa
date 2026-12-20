from rest_framework import status, views
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import AccessToken

from .models import Notification
from .serializers import NotificationSerializer
from .services import _broadcast_read_sync, ensure_upcoming_session_reminders


class NotificationListView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        ensure_upcoming_session_reminders(request.user)
        qs = Notification.objects.filter(recipient=request.user)[:50]
        unread_count = Notification.objects.filter(recipient=request.user, is_read=False).count()
        return Response({
            "notifications": NotificationSerializer(qs, many=True).data,
            "unread_count": unread_count,
        })


class NotificationUnreadCountView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        ensure_upcoming_session_reminders(request.user)
        unread_count = Notification.objects.filter(recipient=request.user, is_read=False).count()
        return Response({"unread_count": unread_count})


class NotificationMarkReadView(views.APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        notif = Notification.objects.filter(id=pk, recipient=request.user).first()
        if not notif:
            return Response({"detail": "Notification not found."}, status=status.HTTP_404_NOT_FOUND)
        if not notif.is_read:
            notif.is_read = True
            notif.save(update_fields=["is_read"])
            _broadcast_read_sync(request.user.id, notification_id=notif.id)
        unread_count = Notification.objects.filter(recipient=request.user, is_read=False).count()
        return Response({
            "notification": NotificationSerializer(notif).data,
            "unread_count": unread_count,
        })


class NotificationMarkAllReadView(views.APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request):
        Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
        _broadcast_read_sync(request.user.id)
        return Response({"unread_count": 0})


class NotificationWsTokenView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"token": str(AccessToken.for_user(request.user))})
