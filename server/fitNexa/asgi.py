"""
ASGI config for fitNexa project.

Routes HTTP → Django, WebSocket → Django Channels ChatConsumer.
Run with: daphne fitNexa.asgi:application
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fitNexa.settings')
django.setup()

from django.conf import settings
from django.core.asgi import get_asgi_application
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import OriginValidator

from chat.middleware import JWTAuthMiddleware
from chat.routing import websocket_urlpatterns
from notifications.routing import websocket_urlpatterns as notification_websocket_urlpatterns

django_asgi_app = get_asgi_application()

ws_allowed_origins = (
    ["*"]
    if settings.DEBUG
    else list(settings.CORS_ALLOWED_ORIGINS) + ["https://api.fitnexa.live"]
)

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": OriginValidator(
        JWTAuthMiddleware(
            URLRouter(websocket_urlpatterns + notification_websocket_urlpatterns)
        ),
        ws_allowed_origins,
    ),
})
