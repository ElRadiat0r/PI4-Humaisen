
from rest_framework import serializers
from .models import AvailabilitySlot, Appointment, Consultation
from apps.experts.models import ExpertProfile
from apps.projects.models import Project
from django.utils.dateparse import parse_datetime
from django.utils import timezone


class AwareDateTimeField(serializers.DateTimeField):
    def to_internal_value(self, value):
        try:
            parsed = parse_datetime(value) if isinstance(value, str) else value
            if parsed is None or timezone.is_naive(parsed):
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise serializers.ValidationError("Use an ISO 8601 date with an explicit timezone offset.")
        return super().to_internal_value(value)


class AvailabilitySlotSerializer(serializers.ModelSerializer):
    rule_id = serializers.IntegerField(read_only=True, allow_null=True)
    starts_at = AwareDateTimeField()
    ends_at = AwareDateTimeField()
    expert_id = serializers.PrimaryKeyRelatedField(source="expert", queryset=ExpertProfile.objects.all())
    class Meta:
        model = AvailabilitySlot
        fields = ["id", "expert_id", "starts_at", "ends_at", "is_available", "rule_id", "note", "created_at", "updated_at"]
        read_only_fields = ["created_at", "updated_at"]

    def validate(self, data):
        start = data.get(
            "starts_at",
            getattr(self.instance, "starts_at", None)
        )
        end = data.get(
            "ends_at",
            getattr(self.instance, "ends_at", None)
        )

        if start and end and end <= start:
            raise serializers.ValidationError(
                "The end time must be after the start time."
            )

        return data

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not (user.role == "admin" or (user.role == "humai" and instance.expert.user_id == user.pk)):
            data.pop("note", None)
        return data



class AppointmentSerializer(serializers.ModelSerializer):
    starts_at = AwareDateTimeField(required=False)
    ends_at = AwareDateTimeField(required=False)
    consultation_id = serializers.IntegerField(source="consultation.pk", read_only=True)
    expert_id = serializers.PrimaryKeyRelatedField(source="expert", queryset=ExpertProfile.objects.all())
    project_id = serializers.PrimaryKeyRelatedField(source="project", queryset=Project.objects.all())
    class Meta:
        model = Appointment
        fields = ["id", "expert_id", "project_id", "consultation_id", "legacy_consultation_id", "slot", "starts_at", "ends_at", "status", "cancellation_reason", "created_at", "updated_at"]
        validators = []
        read_only_fields = [
            "legacy_consultation_id",
            "status",
            "cancellation_reason",
            "created_at",
            "updated_at",
        ]

    def validate(self, data):
        if ("starts_at" in data) != ("ends_at" in data):
            raise serializers.ValidationError("Supply both starts_at and ends_at, or neither.")
        slot = data.get("slot")
        expert_id = getattr(data.get("expert"), "pk", None)

        if slot:
            if expert_id != slot.expert_id:
                raise serializers.ValidationError(
                    "The selected slot does not belong to this expert."
                )

        return data


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, default="", allow_blank=True, max_length=2000)


class RescheduleSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField(min_value=1)
    starts_at = AwareDateTimeField(required=False)
    ends_at = AwareDateTimeField(required=False)

    def validate(self, data):
        if ("starts_at" in data) != ("ends_at" in data):
            raise serializers.ValidationError("Supply both starts_at and ends_at, or neither.")
        return data


class AlternativeQuerySerializer(serializers.Serializer):
    starts_at = AwareDateTimeField(required=False)
    ends_at = AwareDateTimeField(required=False)

    def validate(self, data):
        if ("starts_at" in data) != ("ends_at" in data):
            raise serializers.ValidationError("Supply both starts_at and ends_at, or neither.")
        if "starts_at" in data and (data["starts_at"] <= timezone.now() or data["ends_at"] <= data["starts_at"]):
            raise serializers.ValidationError("The requested alternative must be a future, positive interval.")
        return data


class CandidateSerializer(serializers.Serializer):
    # Legacy metadata is deliberately ignored. Only this ID restricts the search.
    expert_id = serializers.IntegerField(min_value=1)


class MatchingSerializer(serializers.Serializer):
    min_level = serializers.IntegerField(min_value=1, max_value=3, default=1)
    available_now = serializers.BooleanField(default=False)
    required_skills = serializers.ListField(child=serializers.CharField(max_length=100, allow_blank=False), allow_empty=False, max_length=100)
    starts_at = AwareDateTimeField(required=False)
    ends_at = AwareDateTimeField(required=False)
    candidates = CandidateSerializer(many=True, required=False, max_length=500)

    def validate_required_skills(self, value):
        return sorted({skill.strip().casefold() for skill in value})

    def validate(self, data):
        if data["available_now"]:
            return data
        if "starts_at" not in data or "ends_at" not in data:
            raise serializers.ValidationError("Supply starts_at and ends_at for a scheduled search.")
        if data["ends_at"] <= data["starts_at"]:
            raise serializers.ValidationError({"ends_at": "The end time must be after the start time."})
        if data["starts_at"] <= timezone.now():
            raise serializers.ValidationError({"starts_at": "The requested time must be in the future."})
        return data


class ImmediateBookingSerializer(serializers.Serializer):
    project_id = serializers.PrimaryKeyRelatedField(source="project", queryset=Project.objects.all())
    expert_id = serializers.PrimaryKeyRelatedField(source="expert", queryset=ExpertProfile.objects.all())
    slot = serializers.PrimaryKeyRelatedField(queryset=AvailabilitySlot.objects.all())
    required_skills = serializers.ListField(child=serializers.CharField(max_length=100, allow_blank=False), allow_empty=False, max_length=100)
    min_level = serializers.IntegerField(min_value=1, max_value=3, default=1)

    def validate_required_skills(self, value):
        return sorted({skill.strip().casefold() for skill in value})


class AgendaQuerySerializer(serializers.Serializer):
    expert_id = serializers.IntegerField(required=False, min_value=1)
    project_id = serializers.IntegerField(required=False, min_value=1)


class ConsultationSerializer(serializers.ModelSerializer):
    project_id = serializers.IntegerField(source="appointment.project_id", read_only=True)
    expert_id = serializers.IntegerField(source="appointment.expert_id", read_only=True)

    class Meta:
        model = Consultation
        fields = ["id", "appointment", "project_id", "expert_id", "status", "started_at", "completed_at", "created_at"]
        read_only_fields = fields
