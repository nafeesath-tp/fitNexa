
from django.views.decorators.csrf import csrf_protect
from django.urls import path

from .views import (
    SignupAPIView, VerifyOTPAPIView, ResendOTPAPIView, LoginAPIView, LogoutAPIView,
    ForgotPasswordAPIView, VerifyResetOTPAPIView, ResetPasswordAPIView,
    MeAPIView, GoogleAuthAPIView, GoogleSignupAPIView, TokenRefreshAPIView,
)

urlpatterns = [
    path("signup/", csrf_protect(SignupAPIView.as_view()), name="signup"),
    path("verify-otp/", csrf_protect(VerifyOTPAPIView.as_view()), name="verify-otp"),
    path("resend-otp/", csrf_protect(ResendOTPAPIView.as_view()), name="resend-otp"),
    path("login/", csrf_protect(LoginAPIView.as_view()), name="login"),
    path("logout/", csrf_protect(LogoutAPIView.as_view()), name="logout"),
    path("forgot-password/", csrf_protect(ForgotPasswordAPIView.as_view()), name="forgot-password"),
    path("verify-reset-otp/", csrf_protect(VerifyResetOTPAPIView.as_view()), name="verify-reset-otp"),
    path("reset-password/", csrf_protect(ResetPasswordAPIView.as_view()), name="reset-password"),
    path("me/", csrf_protect(MeAPIView.as_view()), name="me"),
    path("token/refresh/", csrf_protect(TokenRefreshAPIView.as_view()), name="token-refresh"),
    path("google-auth/", csrf_protect(GoogleAuthAPIView.as_view()), name="google-auth"),
    path("google-signup/", csrf_protect(GoogleSignupAPIView.as_view()), name="google-signup"),
]