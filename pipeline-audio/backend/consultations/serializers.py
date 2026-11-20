from django.urls import reverse
from rest_framework import serializers

from . import services
from .models import Consultation


class ConsultationCreateSerializer(serializers.Serializer):
    appointment_id = serializers.UUIDField()


class ConsultationSerializer(serializers.ModelSerializer):
    appointment_id = serializers.UUIDField(read_only=True)
    project_id = serializers.UUIDField(source="appointment.project_id", read_only=True)
    recordings_count = serializers.SerializerMethodField()

    class Meta:
        model = Consultation
        fields = [
            "id",
            "appointment_id",
            "project_id",
            "mode",
            "status",
            "started_at",
            "ended_at",
            "recording_allowed",
            "room_name",
            "transcript_version",
            "recordings_count",
            "last_error",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_recordings_count(self, obj):
        return services.recordings_of(obj).count()


class RecordingSerializer(serializers.Serializer):
    part = serializers.IntegerField(source="version")
    checksum = serializers.CharField()
    size_bytes = serializers.IntegerField(source="provenance.size_bytes", default=None)
    content_type = serializers.CharField(source="provenance.content_type", default="")
    source = serializers.CharField(source="provenance.source", default="upload")
    speaker = serializers.CharField(source="provenance.speaker", default="unknown")
    started_at = serializers.CharField(source="provenance.started_at", default=None, allow_null=True)
    created_at = serializers.DateTimeField()
    download_url = serializers.SerializerMethodField()

    def get_download_url(self, obj):
        request = self.context["request"]
        return request.build_absolute_uri(
            reverse("consultation-recording-file", kwargs={"pk": obj.owner_id, "part": obj.version})
        )
