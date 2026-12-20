"""
ASGI config for fitNexa project.

Routes HTTP → Django, WebSocket → Django Channels ChatConsumer.
Run with: daphne fitNexa.asgi:application
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fitNexa.settings')
django.setup()

from django.core.asgi import get_asgi_application
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator

from chat.middleware import JWTAuthMiddleware
from chat.routing import websocket_urlpatterns
from notifications.routing import websocket_urlpatterns as notification_websocket_urlpatterns

django_asgi_app = get_asgi_application()

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": AllowedHostsOriginValidator(
        JWTAuthMiddleware(
            URLRouter(websocket_urlpatterns + notification_websocket_urlpatterns)
        )
    ),
})
