from rest_framework import serializers

from accounts.models import TrainerProfile


def submit_trainer_onboarding(user, validated_data):
    """
    Business logic for trainer onboarding.

    Rules:
    - User must have role == TRAINER (enforced by IsTrainer permission upstream)
    - TrainerProfile must not already exist for this user
    - Creates profile with approval_status = PENDING

    Returns the created TrainerProfile.
    """
    profile = TrainerProfile.objects.filter(user=user).first()
    
    if profile:
        if profile.approval_status != TrainerProfile.ApprovalStatus.REJECTED:
            raise serializers.ValidationError(
                {"detail": "You have already submitted your onboarding profile."}
            )
        
        # Update existing rejected profile
        for attr, value in validated_data.items():
            setattr(profile, attr, value)
            
        profile.approval_status = TrainerProfile.ApprovalStatus.PENDING
        profile.rejection_reason = None
        profile.save()
        from notifications.models import Notification
        from notifications.services import notify_admins
        notify_admins(Notification.NotificationType.TRAINER_ONBOARDING_SUBMITTED, related_object_id=profile.id)
        return profile

    profile = TrainerProfile.objects.create(
        user=user,
        **validated_data,
    )

    from notifications.models import Notification
    from notifications.services import notify_admins
    notify_admins(Notification.NotificationType.TRAINER_ONBOARDING_SUBMITTED, related_object_id=profile.id)

    return profile


def update_trainer_profile(user, validated_data):
    """
    Update supplied fields on the authenticated trainer's existing profile
    without altering approval status.
    """
    profile = TrainerProfile.objects.filter(user=user).first()
    if not profile:
        raise serializers.ValidationError(
            {"detail": "Onboarding profile not found. Please complete onboarding first."}
        )

    updates = {
        attr: value
        for attr, value in validated_data.items()
        if not (attr in ("profile_image", "certificate") and value is None)
    }

    if not updates:
        raise serializers.ValidationError(
            {"detail": "No fields provided for update."}
        )

    for attr, value in updates.items():
        setattr(profile, attr, value)

    profile.save()
    return profile
