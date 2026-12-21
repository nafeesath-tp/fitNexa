"""
URL configuration for fitNexa project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie


from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from accounts.views import PublicSpecializationListAPIView
@ensure_csrf_cookie
def csrf_token_view(request):
    return JsonResponse({
        "csrfToken": get_token(request)
    })

urlpatterns = [
    path('api/csrf/', csrf_token_view, name='csrf-token'),
    path('admin/', admin.site.urls),
    path('api/auth/', include('accounts.urls')),
    path('api/public/specializations/', PublicSpecializationListAPIView.as_view(), name="public-specializations"),
    path('api/trainer/', include('trainer.urls')),
    path('api/client/', include('client.urls')),
    path('api/admin/', include('admin_api.urls')),
    path('api/subscriptions/', include('subscriptions.urls')),
    path('api/content/', include('content.urls')),
    path('api/client-management/', include('client_management.urls')),
    path('api/workouts/', include('workout_plans.urls')),
    path('api/diets/', include('diet_plans.urls')),
    path('api/ai-plans/', include('ai_plans.urls')),
    path('api/scheduling/', include('scheduling.urls')),
    path('api/group-workouts/', include('group_workouts.urls')),
    path('api/video-sessions/', include('video_sessions.urls')),
    path('api/chat/', include('chat.urls')),
    path('api/notifications/', include('notifications.urls')),
    path('api/payments/', include('payments.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
