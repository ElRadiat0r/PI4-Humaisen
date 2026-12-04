
from rest_framework import serializers
from .models import AvailabilitySlot, Appointment
from apps.experts.models import ExpertProfile
from apps.projects.models import Project


class AvailabilitySlotSerializer(serializers.ModelSerializer):
    expert_id = serializers.PrimaryKeyRelatedField(source="expert", queryset=ExpertProfile.objects.all())
    class Meta:
        model = AvailabilitySlot
        fields = ["id", "expert_id", "starts_at", "ends_at", "is_available", "note", "created_at", "updated_at"]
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



class AppointmentSerializer(serializers.ModelSerializer):
    expert_id = serializers.PrimaryKeyRelatedField(source="expert", queryset=ExpertProfile.objects.all())
    project_id = serializers.PrimaryKeyRelatedField(source="project", queryset=Project.objects.all())
    class Meta:
        model = Appointment
        fields = ["id", "expert_id", "project_id", "consultation_id", "slot", "status", "cancellation_reason", "created_at", "updated_at"]
        validators = []
        read_only_fields = [
            "status",
            "cancellation_reason",
            "created_at",
            "updated_at",
        ]

    def validate(self, data):
        slot = data.get("slot")
        expert_id = getattr(data.get("expert"), "pk", None)

        if slot:
            if not slot.is_available:
                raise serializers.ValidationError(
                    "This time slot is unavailable."
                )

            if expert_id != slot.expert_id:
                raise serializers.ValidationError(
                    "The selected slot does not belong to this expert."
                )

        return data


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, default="", allow_blank=True, max_length=2000)


class RescheduleSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField(min_value=1)
