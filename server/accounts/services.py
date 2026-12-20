from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from .models import User, EmailOTP
from .utils import generate_otp, send_otp_email


@transaction.atomic
def signup_user(validated_data):
    """
    Create a new user, generate OTP, and send verification email.
    Returns the created user.
    """
    validated_data.pop("confirm_password", None)
    password = validated_data.pop("password")

    user = User.objects.create_user(
        password=password,
        **validated_data,
    )

    otp = generate_otp()

    EmailOTP.objects.create(
        user=user,
        otp=otp,
        purpose=EmailOTP.Purpose.SIGNUP,
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    send_otp_email(email=user.email, otp=otp)

    return user


def verify_otp(validated_data):
    """
    Verify the OTP for a given email.
    Activates the user on success.
    Raises ValidationError on failure.
    """
    email = validated_data["email"]
    otp = validated_data["otp"]

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        raise serializers.ValidationError({"email": "No account found with this email."})

    if user.is_verified:
        raise serializers.ValidationError({"email": "Email is already verified."})

    otp_record = (
        EmailOTP.objects.filter(
            user=user,
            
            purpose=EmailOTP.Purpose.SIGNUP,
            is_used=False,
            
        )
        .order_by("-created_at")
        .first()
    )

    if not otp_record:
        raise serializers.ValidationError({"otp": "Invalid OTP."})
    if otp_record.otp!=otp:
        raise serializers.ValidationError({"otp":"Invalid OTP"})
    if otp_record.expires_at <= timezone.now():
        raise serializers.ValidationError(
            {"otp": "OTP has expired. Please request a new OTP."}
        )

    # Mark OTP as used and activate user
    otp_record.is_used = True
    otp_record.save(update_fields=["is_used"])

    user.is_verified = True
    user.save(update_fields=["is_verified"])

    from notifications.models import Notification
    from notifications.services import notify_admins
    if user.role == User.Role.CLIENT:
        notify_admins(Notification.NotificationType.NEW_CLIENT_REGISTERED, related_object_id=user.id)
    elif user.role == User.Role.TRAINER:
        notify_admins(Notification.NotificationType.NEW_TRAINER_REGISTERED, related_object_id=user.id)

    return user


@transaction.atomic
def resend_otp(validated_data):
    """
    Resend OTP to a user. Invalidates previous unused OTPs for the same purpose.
    Returns None.
    """
    email = validated_data["email"]
    purpose = validated_data.get("purpose", EmailOTP.Purpose.SIGNUP)

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        # Silently return to prevent email enumeration
        return

    if user.is_verified and purpose == EmailOTP.Purpose.SIGNUP:
        raise serializers.ValidationError({"email": "Email is already verified."})

    # Invalidate previous unused OTPs for this purpose
    EmailOTP.objects.filter(
        user=user,
        purpose=purpose,
        is_used=False
    ).update(is_used=True)

    # Generate and save new OTP
    otp = generate_otp()
    
    EmailOTP.objects.create(
        user=user,
        otp=otp,
        purpose=purpose,
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    send_otp_email(email=user.email, otp=otp)


def login_user(validated_data):
    """
    Authenticate user, check account state, and generate JWT tokens.
    Returns an extensible dict: { user, access, refresh }.
    Raises ValidationError on any failure.
    """
    email = validated_data["email"]
    password = validated_data["password"]

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        raise serializers.ValidationError({"email": "No account found with this email."})

    if not user.check_password(password):
        raise serializers.ValidationError({"password": "Incorrect password."})

    if not user.is_verified:
        raise serializers.ValidationError(
            {"email": "Please verify your email before logging in."}
        )

    if not user.is_active:
        raise serializers.ValidationError(
            {"email": "Your account has been deactivated. Please contact support."}
        )

    refresh = RefreshToken.for_user(user)
    access = refresh.access_token

    response_data = {
        "id": user.id,
        "email": user.email,
        "role": user.role,
    }

    if user.role == "TRAINER":
        try:
            response_data["approval_status"] = user.trainer_profile.approval_status
        except Exception:
            response_data["approval_status"] = "PENDING_ONBOARDING"
            
    elif user.role == "CLIENT":
        try:
            response_data["is_profile_completed"] = user.client_profile.is_profile_completed
            response_data["first_name"] = user.client_profile.first_name
        except Exception:
            response_data["is_profile_completed"] = False
            
        try:
            from subscriptions.models import ClientSubscription
            active = ClientSubscription.objects.filter(client=user, payment_status="ACTIVE").order_by("-created_at").first()
            response_data["subscription_plan_name"] = active.plan.name if active else "FREE"
        except Exception:
            response_data["subscription_plan_name"] = "FREE"

    return {
        "user": user,
        "access": str(access),
        "refresh": str(refresh),
        "response_data": response_data,
    }


def forgot_password(validated_data):
    """
    Check user exists, generate a PASSWORD_RESET OTP, and send it by email.
    Always returns None — never reveals whether the email is registered
    (prevents user enumeration).
    """
    email = validated_data["email"]

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        # Silent return — don't reveal that the account doesn't exist
        return

    otp = generate_otp()

    EmailOTP.objects.create(
        user=user,
        otp=otp,
        purpose=EmailOTP.Purpose.PASSWORD_RESET,
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    send_otp_email(email=user.email, otp=otp)


def verify_reset_otp(validated_data):
    """
    Validate the PASSWORD_RESET OTP without consuming it.
    The OTP is consumed only when reset_password() is called.
    Raises ValidationError on failure.
    """
    email = validated_data["email"]
    otp = validated_data["otp"]

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        raise serializers.ValidationError({"email": "No account found with this email."})

    otp_record = (
        EmailOTP.objects.filter(
            user=user,
            otp=otp,
            purpose=EmailOTP.Purpose.PASSWORD_RESET,
            is_used=False,
            expires_at__gt=timezone.now(),
        )
        .order_by("-created_at")
        .first()
    )

    if not otp_record:
        raise serializers.ValidationError({"otp": "Invalid or expired OTP."})

    return user


@transaction.atomic
def reset_password(validated_data):
    """
    Verify the PASSWORD_RESET OTP, consume it, and set the new password.
    Raises ValidationError if OTP is invalid or expired.
    """
    email = validated_data["email"]
    otp_value = validated_data.get("otp")
    new_password = validated_data["password"]

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        raise serializers.ValidationError({"email": "No account found with this email."})

    otp_record = (
        EmailOTP.objects.filter(
            user=user,
            otp=otp_value,
            purpose=EmailOTP.Purpose.PASSWORD_RESET,
            is_used=False,
            expires_at__gt=timezone.now(),
        )
        .order_by("-created_at")
        .first()
    )

    if not otp_record:
        raise serializers.ValidationError({"otp": "Invalid or expired OTP."})

    # Consume OTP and set new password atomically
    otp_record.is_used = True
    otp_record.save(update_fields=["is_used"])

    user.set_password(new_password)
    user.save(update_fields=["password"])

    return user
