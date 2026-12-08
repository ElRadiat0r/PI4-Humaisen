"""Append-only agenda events, written with their successful business mutation.

No historical events are synthesized. This API has no write operation; service
callers append events in the same transaction as the mutation, before deletion.
Only structural metadata is retained, never notes, cancellation reasons or JWTs.
"""
from datetime import date, datetime
import re

from django.db import connection
from rest_framework import serializers, viewsets
from rest_framework.permissions import IsAuthenticated

from .models import AgendaAuditEvent


OBJECT_TYPES = (
    "availabilityslot", "appointment", "consultation", "availabilityrule", "availabilityexception",
)
STATUS_VALUES = {
    "planned", "in_progress", "completed", "cancelled", "confirmed",
    "DRAFT", "SUBMITTED", "MATCHED", "SCHEDULED", "IN_PROGRESS", "DELIVERED", "CLOSED", "CANCELLED",
}
FIELD_NAMES = {
    "starts_at", "ends_at", "slot", "expert", "project", "is_available", "manual_blocked",
    "note", "rule", "weekdays", "start_time", "end_time", "date_from", "date_to",
    "timezone", "is_active", "status",
}
METADATA_KEYS = frozenset({
    "starts_at", "ends_at", "slot_id", "status", "rule_id", "date", "generated_count",
    "is_active", "changed_fields", "min_level",
})


def safe_metadata(metadata):
    """Keep a small typed allow-list rather than copying arbitrary request data."""
    result = {}
    if not isinstance(metadata, dict):
        return result
    for key in METADATA_KEYS.intersection(metadata):
        value = metadata[key]
        if key in {"starts_at", "ends_at", "date"}:
            try:
                if isinstance(value, (date, datetime)):
                    result[key] = value.isoformat()
                elif isinstance(value, str):
                    parsed = date.fromisoformat(value) if key == "date" else datetime.fromisoformat(value.replace("Z", "+00:00"))
                    result[key] = parsed.isoformat()
            except ValueError:
                pass
        elif key in {"slot_id", "rule_id", "generated_count", "min_level"}:
            lower = 0 if key == "generated_count" else 1
            upper = 3 if key == "min_level" else 2**63 - 1
            if type(value) is int and lower <= value <= upper:
                result[key] = value
        elif key == "is_active" and type(value) is bool:
            result[key] = value
        elif key == "status" and isinstance(value, str) and value in STATUS_VALUES:
            result[key] = value
        elif key == "changed_fields" and isinstance(value, (list, tuple)):
            result[key] = sorted({field for field in value if isinstance(field, str) and field in FIELD_NAMES})
    return result


def record_event(user, action, obj, *, expert_id=None, appointment=None, metadata=None):
    """Append exactly one event; callers skip this function for idempotent no-ops.

    The transaction requirement prevents audit failures from leaving a committed
    business mutation without its event. Never use on_commit() for these writes.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("Agenda audit writes require the business transaction.")
    if not user or not user.is_authenticated:
        raise ValueError("An authenticated actor is required.")
    if not isinstance(action, str) or len(action) > 64 or not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*", action):
        raise ValueError("Audit actions must be fixed structural identifiers.")
    object_type = obj._meta.model_name
    if object_type not in OBJECT_TYPES or obj.pk is None:
        raise ValueError("Record an existing agenda object before deleting it.")
    if appointment is None:
        if object_type == "appointment":
            appointment = obj
        elif object_type == "consultation":
            appointment = obj.appointment
    if expert_id is None:
        expert_id = getattr(obj, "expert_id", None)
        if expert_id is None and appointment is not None:
            expert_id = appointment.expert_id
        if expert_id is None and object_type == "availabilityexception":
            expert_id = obj.rule.expert_id
    return AgendaAuditEvent.objects.create(
        actor=user, action=action, object_type=object_type, object_id=obj.pk,
        expert_id=expert_id, appointment=appointment, metadata=safe_metadata(metadata),
    )


class AgendaHistoryQuerySerializer(serializers.Serializer):
    appointment_id = serializers.IntegerField(min_value=1, required=False)
    expert_id = serializers.IntegerField(min_value=1, required=False)
    object_type = serializers.ChoiceField(choices=OBJECT_TYPES, required=False)


class AgendaAuditEventSerializer(serializers.ModelSerializer):
    actor_id = serializers.IntegerField(read_only=True)
    expert_id = serializers.IntegerField(read_only=True, allow_null=True)
    appointment_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = AgendaAuditEvent
        fields = ["id", "actor_id", "action", "object_type", "object_id", "expert_id", "appointment_id", "created_at", "metadata"]
        read_only_fields = fields


class AgendaHistoryViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = AgendaAuditEventSerializer
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        query = AgendaHistoryQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        user = self.request.user
        events = AgendaAuditEvent.objects.all()
        if user.role == "client":
            # Slots and rule operations may expose an expert's private working
            # pattern, so clients receive only their own appointment's events.
            events = events.filter(appointment__project__owner=user)
        elif user.role == "humai":
            events = events.filter(expert__user=user)
        elif user.role != "admin":
            events = events.none()
        return events.filter(**query.validated_data).order_by("-created_at", "-pk")
