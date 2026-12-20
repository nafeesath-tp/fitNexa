
import re

from rest_framework import serializers

from accounts.models import Specialization, TrainerProfile


class _BaseTrainerProfileInputSerializer(serializers.Serializer):
    """
    Shared field definitions and validators for trainer onboarding and profile updates.
    """

    first_name = serializers.CharField(min_length=2, max_length=100)

    last_name = serializers.CharField(min_length=2, max_length=100)

    phone = serializers.CharField(max_length=15)

    bio = serializers.CharField(min_length=10)

    experience = serializers.IntegerField(min_value=0, max_value=50)

    specialization = serializers.PrimaryKeyRelatedField(
        queryset=Specialization.objects.filter(is_active=True)
    )

    profile_image = serializers.ImageField(required=False, allow_null=True)

    certificate = serializers.FileField(required=False, allow_null=True)

    def validate_phone(self, value):
        """
        Phone must be exactly 10 digits, cannot start with 0,
        cannot be all the same digit, and cannot be a sequential pattern.
        Matches frontend: /^[1-9][0-9]{9}$/
        """
        if not re.match(r'^[1-9][0-9]{9}$', value):
            raise serializers.ValidationError(
                'Phone number must be exactly 10 digits and cannot start with 0.'
            )
        # Reject all-same digits (e.g. 9999999999)
        if len(set(value)) == 1:
            raise serializers.ValidationError(
                'Phone number cannot be all the same digit.'
            )
        # Reject the specific sequential pattern
        if value == '1234567890':
            raise serializers.ValidationError(
                'Invalid phone number sequence.'
            )
        return value

    def validate_certificate(self, value):
        """
        Certificate must be a PDF file. Max size 5 MB.
        """
        if value is None:
            return value
        allowed_types = ['application/pdf']
        max_size = 5 * 1024 * 1024  # 5 MB

        content_type = getattr(value, 'content_type', None)
        if content_type and content_type not in allowed_types:
            raise serializers.ValidationError(
                'Only PDF format is supported for certificates.'
            )
        if value.size > max_size:
            raise serializers.ValidationError(
                'Certificate file size cannot exceed 5 MB.'
            )
        return value

    def validate_profile_image(self, value):
        """
        Profile image must be jpeg, png, or webp. Max size 5 MB.
        """
        if value is None:
            return value
        allowed_types = ['image/jpeg', 'image/png', 'image/webp']
        max_size = 5 * 1024 * 1024  # 5 MB

        content_type = getattr(value, 'content_type', None)
        if content_type and content_type not in allowed_types:
            raise serializers.ValidationError(
                'Only JPEG, PNG, and WebP formats are supported for profile images.'
            )
        if value.size > max_size:
            raise serializers.ValidationError(
                'Profile image file size cannot exceed 5 MB.'
            )
        return value


class TrainerOnboardingSerializer(_BaseTrainerProfileInputSerializer):
    """
    Validates trainer onboarding input only.
    No database operations here — that belongs in the service layer.
    """

    certificate = serializers.FileField(required=True)


class TrainerProfileUpdateSerializer(_BaseTrainerProfileInputSerializer):
    """
    Validates partial updates to an existing trainer profile.
    """

    certificate = serializers.FileField(required=False, allow_null=True)


class SpecializationSerializer(serializers.ModelSerializer):

    class Meta:
        model = Specialization
        fields = ["id", "name", "description"]


class TrainerProfileSerializer(serializers.ModelSerializer):
    """
    Read-only serializer for displaying trainer profile data.
    """

    specialization = SpecializationSerializer(read_only=True)

    email = serializers.EmailField(source="user.email", read_only=True)

    certificate = serializers.SerializerMethodField()
    certificate_download = serializers.SerializerMethodField()
    profile_image = serializers.SerializerMethodField()

    class Meta:
        model = TrainerProfile
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "phone",
            "bio",
            "experience",
            "specialization",
            "profile_image",
            "certificate",
            "certificate_download",
            "approval_status",
            "rejection_reason",
            "created_at",
        ]
        read_only_fields = fields

    def get_certificate(self, obj):
        """Return URL for viewing certificate (converted to image for Cloudinary free tier)."""
        if obj.certificate:
            try:
                url = obj.certificate.url
                
                # For Cloudinary, ensure it is served as an image to bypass PDF security restrictions (401 Unauthorized)
                if 'cloudinary.com' in url:
                    if url.endswith('.pdf'):
                        url = url.replace('.pdf', '.png')
                        url = url.replace('/upload/', '/upload/pg_1,w_800,q_auto,f_auto/')
                    elif not any(url.endswith(ext) for ext in ['.jpg', '.jpeg', '.png', '.gif', '.webp']):
                        # If it has no standard image extension (like when Cloudinary drops .pdf), append .png
                        url = url + '.png'
                        url = url.replace('/upload/', '/upload/pg_1,w_800,q_auto,f_auto/')
                
                return url
            except Exception as e:
                return None
        return None
    
    def get_certificate_download(self, obj):
        """Return URL for downloading the certificate as a high-quality image or pdf."""
        if obj.certificate:
            try:
                url = obj.certificate.url
                if 'cloudinary.com' in url:
                    # If it has no extension, append .pdf so the downloaded file has the correct extension
                    if not any(url.endswith(ext) for ext in ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.pdf']):
                        url = url + '.pdf'
                    # Always force attachment download
                    if '/upload/' in url and 'fl_attachment' not in url:
                        url = url.replace('/upload/', '/upload/fl_attachment/')
                return url
            except Exception as e:
                return None
        return None
    
    def get_profile_image(self, obj):
        """Return the full URL for the profile image."""
        if obj.profile_image:
            url = obj.profile_image.url
            # Cloudinary URLs are already absolute, don't modify them
            if url.startswith('http://') or url.startswith('https://'):
                return url
            # For local files, build absolute URI
            request = self.context.get('request')
            if request is not None:
                return request.build_absolute_uri(url)
            return url
        return None
