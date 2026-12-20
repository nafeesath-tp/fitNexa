from rest_framework import serializers
from .models import VideoSession
from datetime import datetime
from django.utils import timezone

class VideoSessionSerializer(serializers.ModelSerializer):
    session_type = serializers.SerializerMethodField()
    session_date = serializers.SerializerMethodField()
    session_start_time = serializers.SerializerMethodField()
    session_end_time = serializers.SerializerMethodField()
    session_start_at = serializers.SerializerMethodField()
    session_end_at = serializers.SerializerMethodField()

    def get_session_type(self, obj):
        return obj.session_type
    def get_session_date(self, obj):
        session = obj.personal_session or obj.group_session
        return session.date if session else None

    def get_session_start_time(self, obj):
        session = obj.personal_session or obj.group_session
        return session.start_time if session else None

    def get_session_end_time(self, obj):
        session = obj.personal_session or obj.group_session
        return session.end_time if session else None
    def get_session_start_at(self, obj):
        session = obj.personal_session or obj.group_session

        if not session:
            return None

        dt = datetime.combine(session.date, session.start_time)

        return timezone.make_aware(
            dt,
            timezone.get_current_timezone()
        )


    def get_session_end_at(self, obj):
        session = obj.personal_session or obj.group_session

        if not session:
            return None

        dt = datetime.combine(session.date, session.end_time)

        return timezone.make_aware(
            dt,
            timezone.get_current_timezone()
        )

    class Meta:
        model = VideoSession
        fields = [
            'id', 'session_type', 'status', 'started_at',
            'ended_at', 'duration_seconds', 'room_name',
            'personal_session', 'group_session','session_date',
            'session_start_time',
            'session_end_time',
            'session_start_at',
            'session_end_at',

        ]

class VideoSessionJoinResponseSerializer(serializers.Serializer):
    room_name = serializers.CharField()
    server_url = serializers.CharField()
    token = serializers.CharField()

class AdminVideoSessionLogSerializer(serializers.ModelSerializer):
    session_type = serializers.SerializerMethodField()
    trainer_name = serializers.SerializerMethodField()
    participants_info = serializers.SerializerMethodField()

    class Meta:
        model = VideoSession
        fields = [
            'id', 'room_name', 'session_type', 'trainer_name', 
            'participants_info', 'status', 'started_at', 'ended_at', 
            'duration_seconds', 'created_at'
        ]

    def get_session_type(self, obj):
        return obj.session_type

    def get_trainer_name(self, obj):
        if obj.personal_session:
            return obj.personal_session.trainer.email
        elif obj.group_session:
            return obj.group_session.group_workout.trainer.email
        return "Unknown"

    def get_participants_info(self, obj):
        if obj.personal_session:
            return [obj.personal_session.client.email]
        elif obj.group_session:
            return [p.client.email for p in obj.group_session.participants.all()]
        return []
