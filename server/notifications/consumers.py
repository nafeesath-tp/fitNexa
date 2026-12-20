import json
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer

from .services import ensure_upcoming_session_reminders, notification_group_name


class NotificationConsumer(AsyncWebsocketConsumer):
    """Real-time notification WebSocket consumer per authenticated user."""

    async def connect(self):
        self.user = self.scope.get("user")
        if not self.user or not self.user.is_authenticated:
            await self.close(code=4001)
            return

        self.group_name = notification_group_name(self.user.id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

        await self._check_session_reminders()

    async def disconnect(self, close_code):
        if hasattr(self, "group_name") and self.channel_layer:
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def notification_created(self, event):
        await self.send(text_data=json.dumps({
            "type": "notification.created",
            "notification": event["notification"],
            "unread_count": event["unread_count"],
        }))

    async def notification_read_sync(self, event):
        await self.send(text_data=json.dumps({
            "type": "notification.read_sync",
            "notification_id": event.get("notification_id"),
            "unread_count": event["unread_count"],
        }))

    @database_sync_to_async
    def _check_session_reminders(self):
        ensure_upcoming_session_reminders(self.user)
