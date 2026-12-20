from django.db import migrations


def backfill_video_completed_earnings(apps, schema_editor):
    VideoSession = apps.get_model("video_sessions", "VideoSession")
    TrainerEarning = apps.get_model("payments", "TrainerEarning")

    ended_pt_ids = list(
        VideoSession.objects.filter(
            status="ENDED",
            personal_session_id__isnull=False,
            personal_session__status="COMPLETED",
        ).values_list("personal_session_id", flat=True)
    )
    if ended_pt_ids:
        existing_pt = set(
            TrainerEarning.objects.filter(personal_session_id__in=ended_pt_ids)
            .values_list("personal_session_id", flat=True)
        )
        missing_pt_ids = [pid for pid in ended_pt_ids if pid not in existing_pt]
        if missing_pt_ids:
            from scheduling.models import PersonalTrainingSession
            from payments.services import process_personal_session_completion

            for ps in PersonalTrainingSession.objects.filter(id__in=missing_pt_ids).select_related("client", "trainer"):
                process_personal_session_completion(ps)

    ended_gw_ids = list(
        VideoSession.objects.filter(
            status="ENDED",
            group_session_id__isnull=False,
            group_session__status="COMPLETED",
        ).values_list("group_session_id", flat=True)
    )
    if ended_gw_ids:
        existing_gw = set(
            TrainerEarning.objects.filter(group_session_id__in=ended_gw_ids)
            .values_list("group_session_id", flat=True)
        )
        missing_gw_ids = [gid for gid in ended_gw_ids if gid not in existing_gw]
        if missing_gw_ids:
            from group_workouts.models import GroupWorkoutSession
            from payments.services import process_group_session_completion

            for gs in GroupWorkoutSession.objects.filter(id__in=missing_gw_ids):
                process_group_session_completion(gs)


class Migration(migrations.Migration):

    dependencies = [
        ("payments", "0005_normalize_usd_to_inr_records"),
        ("video_sessions", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(backfill_video_completed_earnings, migrations.RunPython.noop),
    ]
