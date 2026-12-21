
from django.views.decorators.csrf import csrf_protect
from django.urls import path

from .views import (
    SignupAPIView, VerifyOTPAPIView, ResendOTPAPIView, LoginAPIView, LogoutAPIView,
    ForgotPasswordAPIView, VerifyResetOTPAPIView, ResetPasswordAPIView,
    MeAPIView, GoogleAuthAPIView, GoogleSignupAPIView, TokenRefreshAPIView,
)


def csrf_protected_view(view_cls):
    """Clear DRF's APIView csrf_exempt flag so Django csrf_protect enforces CSRF."""
    view = view_cls.as_view()
    view.csrf_exempt = False
    return csrf_protect(view)


urlpatterns = [
    path("signup/", csrf_protected_view(SignupAPIView), name="signup"),
    path("verify-otp/", csrf_protected_view(VerifyOTPAPIView), name="verify-otp"),
    path("resend-otp/", csrf_protected_view(ResendOTPAPIView), name="resend-otp"),
    path("login/", csrf_protected_view(LoginAPIView), name="login"),
    path("logout/", csrf_protected_view(LogoutAPIView), name="logout"),
    path("forgot-password/", csrf_protected_view(ForgotPasswordAPIView), name="forgot-password"),
    path("verify-reset-otp/", csrf_protected_view(VerifyResetOTPAPIView), name="verify-reset-otp"),
    path("reset-password/", csrf_protected_view(ResetPasswordAPIView), name="reset-password"),
    path("me/", csrf_protected_view(MeAPIView), name="me"),
    path("token/refresh/", csrf_protected_view(TokenRefreshAPIView), name="token-refresh"),
    path("google-auth/", csrf_protected_view(GoogleAuthAPIView), name="google-auth"),
    path("google-signup/", csrf_protected_view(GoogleSignupAPIView), name="google-signup"),
]