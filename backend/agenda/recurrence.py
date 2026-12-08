"""Bounded weekly availability rules; generation runs only on explicit API access."""
from datetime import datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.experts.models import ExpertProfile
from .models import AvailabilityException, AvailabilityRule, AvailabilitySlot, Appointment
from .permissions import require_expert
from .services import Conflict
from .audit import record_event


class RuleSerializer(serializers.ModelSerializer):
    expert_id = serializers.PrimaryKeyRelatedField(source="expert", queryset=ExpertProfile.objects.all())
    weekdays = serializers.ListField(child=serializers.IntegerField(min_value=0, max_value=6), allow_empty=False, max_length=7)
    start_time = serializers.TimeField(format="%H:%M", input_formats=["%H:%M", "%H:%M:%S"])
    end_time = serializers.TimeField(format="%H:%M", input_formats=["%H:%M", "%H:%M:%S"])
    generation = serializers.JSONField(read_only=True)

    class Meta:
        model = AvailabilityRule
        fields = ["id", "expert_id", "weekdays", "start_time", "end_time", "date_from", "date_to", "timezone", "is_active", "generation"]
        extra_kwargs = {"date_from": {"required": False}, "date_to": {"required": False}, "timezone": {"required": False}}

    def validate(self, data):
        current = self.instance
        expert = data.get("expert", getattr(current, "expert", None))
        if current and expert.pk != current.expert_id:
            raise ValidationError({"expert_id": "The expert of a rule cannot be changed."})
        tz_name = data.get("timezone", getattr(current, "timezone", expert.timezone))
        try:
            zone = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            raise ValidationError({"timezone": "Use a valid IANA timezone, e.g. Europe/Paris."})
        start = data.get("date_from", getattr(current, "date_from", timezone.now().astimezone(zone).date()))
        end = data.get("date_to", getattr(current, "date_to", start + timedelta(days=27)))
        if end < start or (end - start).days >= 90:
            raise ValidationError({"date_to": "The inclusive rule period must contain 1 to 90 days."})
        start_time = data.get("start_time", getattr(current, "start_time", None))
        end_time = data.get("end_time", getattr(current, "end_time", None))
        if start_time and end_time and end_time <= start_time:
            raise ValidationError({"end_time": "The end time must follow the start time on the same day."})
        if current is None:
            data.update(timezone=tz_name, date_from=start, date_to=end)
        if "weekdays" in data:
            data["weekdays"] = sorted(set(data["weekdays"]))
        return data


class ExceptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = AvailabilityException
        fields = ["id", "date", "reason"]
        read_only_fields = ["id"]


def wall_time_to_utc(day, clock_time, zone):
    """Use fold=0 for ambiguous walls; reject walls that do not round-trip."""
    naive = datetime.combine(day, clock_time)
    local = naive.replace(tzinfo=zone, fold=0)
    utc = local.astimezone(dt_timezone.utc)
    if utc.astimezone(zone).replace(tzinfo=None) != naive:
        return None
    return utc


def desired_occurrences(rule, now):
    desired, warnings = {}, []
    if not rule.is_active:
        return desired, warnings
    zone = ZoneInfo(rule.timezone)
    excluded = set(rule.exceptions.values_list("date", flat=True))
    for offset in range((rule.date_to - rule.date_from).days + 1):
        day = rule.date_from + timedelta(days=offset)
        if day.weekday() not in rule.weekdays or day in excluded:
            continue
        start = wall_time_to_utc(day, rule.start_time, zone)
        end = wall_time_to_utc(day, rule.end_time, zone)
        if start is None or end is None or end <= start:
            warnings.append(f"{day.isoformat()}: nonexistent or invalid local interval skipped ({rule.timezone}).")
            continue
        if start > now:
            desired[(start, end)] = day
    return desired, warnings


def generate_locked(rule, *, actor, reconcile=False):
    """Caller holds the expert and rule locks. Manual slots are never modified."""
    now = timezone.now()
    desired, warnings = desired_occurrences(rule, now)
    existing = list(AvailabilitySlot.objects.select_for_update().filter(rule=rule).order_by("pk"))
    if reconcile:
        for slot in existing:
            if slot.starts_at <= now or (slot.starts_at, slot.ends_at) in desired:
                continue
            if slot.appointments.filter(status=Appointment.Status.CONFIRMED).exists():
                warnings.append(f"Slot {slot.pk}: confirmed appointment retained at its original time.")
            elif slot.appointments.exists() or slot.manual_blocked:
                if slot.is_available:
                    slot.is_available = False
                    slot.save(update_fields=["is_available", "updated_at"])
                    record_event(actor, "availability.rule_blocked", slot, metadata={"rule_id": rule.pk, "is_active": False})
            else:
                record_event(actor, "availability.deleted", slot, metadata={"rule_id": rule.pk})
                slot.delete()
    created = 0
    for (start, end), day in desired.items():
        exact = AvailabilitySlot.objects.filter(expert_id=rule.expert_id, starts_at=start, ends_at=end).first()
        if exact:
            if exact.rule_id != rule.pk:
                warnings.append(f"{day.isoformat()}: existing manual or other-rule slot retained; no duplicate created.")
            elif reconcile and not exact.is_available and not exact.manual_blocked and not exact.appointments.filter(status=Appointment.Status.CONFIRMED).exists():
                exact.is_available = True
                exact.save(update_fields=["is_available", "updated_at"])
                record_event(actor, "availability.rule_unblocked", exact, metadata={"rule_id": rule.pk, "is_active": True})
            continue
        if Appointment.objects.filter(expert_id=rule.expert_id, status=Appointment.Status.CONFIRMED,
                starts_at__lt=end, ends_at__gt=start).exists():
            warnings.append(f"{day.isoformat()}: confirmed overlapping appointment retained; occurrence skipped.")
            continue
        generated = AvailabilitySlot.objects.create(expert_id=rule.expert_id, rule=rule, starts_at=start, ends_at=end)
        record_event(actor, "availability.generated", generated, metadata={"rule_id": rule.pk, "starts_at": start, "ends_at": end})
        created += 1
    return {"created": created, "warnings": warnings}


@transaction.atomic
def mutate_rule(user, *, data=None, original=None, delete=False, generate=False):
    data = data or {}
    expert_id = original.expert_id if original else data["expert"].pk
    expert = get_object_or_404(ExpertProfile.objects.select_for_update(), pk=expert_id)
    require_expert(user, expert)
    rule = get_object_or_404(AvailabilityRule.objects.select_for_update(), pk=original.pk) if original else None
    is_new = rule is None
    changed = [key for key, value in data.items() if rule and getattr(rule, key) != value]
    if rule:
        if "expert" in data and data["expert"].pk != rule.expert_id:
            raise ValidationError({"expert_id": "The expert of a rule cannot be changed."})
        # Revalidate merged values under the lock, not against a stale serializer instance.
        if data:
            merged = {"expert_id": expert.pk, "weekdays": data.get("weekdays", rule.weekdays),
                "start_time": data.get("start_time", rule.start_time), "end_time": data.get("end_time", rule.end_time),
                "date_from": data.get("date_from", rule.date_from), "date_to": data.get("date_to", rule.date_to),
                "timezone": data.get("timezone", rule.timezone), "is_active": data.get("is_active", rule.is_active)}
            serializer = RuleSerializer(rule, data=merged)
            serializer.is_valid(raise_exception=True)
            for key, value in serializer.validated_data.items():
                setattr(rule, key, value)
            rule.save()
    else:
        rule = AvailabilityRule.objects.create(**data)
    if delete:
        rule.is_active = False
    outcome = generate_locked(rule, actor=user, reconcile=bool(data) or delete)
    if delete:
        for exception in rule.exceptions.all():
            record_event(user, "exception.deleted", exception, metadata={"rule_id": rule.pk, "date": exception.date})
        for retained in rule.slots.all():
            record_event(user, "availability.rule_detached", retained, metadata={"rule_id": rule.pk, "changed_fields": ["rule"]})
        record_event(user, "rule.deleted", rule)
        rule.delete()
        return None
    if is_new or changed or outcome["created"]:
        action = "rule.created" if is_new else ("rule.updated" if changed else "rule.generated")
        record_event(user, action, rule, metadata={"generated_count": outcome["created"], "changed_fields": changed, "is_active": rule.is_active})
    rule.generation = outcome
    return rule


@transaction.atomic
def change_exception(user, original, *, data=None, exception_id=None):
    expert = get_object_or_404(ExpertProfile.objects.select_for_update(), pk=original.expert_id)
    require_expert(user, expert)
    rule = get_object_or_404(AvailabilityRule.objects.select_for_update(), pk=original.pk)
    if exception_id is not None:
        exception = get_object_or_404(AvailabilityException.objects.select_for_update(), pk=exception_id, rule=rule)
        record_event(user, "exception.deleted", exception, metadata={"rule_id": rule.pk, "date": exception.date})
        exception.delete()
        generate_locked(rule, actor=user, reconcile=True)
        return None
    day = data["date"]
    if not rule.date_from <= day <= rule.date_to:
        raise ValidationError({"date": "The exception date must fall inside this rule's period."})
    zone = ZoneInfo(rule.timezone)
    slots = list(AvailabilitySlot.objects.select_for_update().filter(rule=rule).order_by("pk"))
    for slot in slots:
        if slot.starts_at.astimezone(zone).date() == day and slot.appointments.filter(status=Appointment.Status.CONFIRMED).exists():
            raise Conflict("Cancel or reschedule the confirmed appointment before excluding this date.")
    previous = AvailabilityException.objects.filter(rule=rule, date=day).first()
    changed = previous is None or previous.reason != data.get("reason", "")
    exception, created = AvailabilityException.objects.update_or_create(rule=rule, date=day, defaults={"reason": data.get("reason", "")})
    if changed:
        record_event(user, "exception.created" if created else "exception.updated", exception, metadata={"rule_id": rule.pk, "date": day})
    generate_locked(rule, actor=user, reconcile=True)
    return exception


class AvailabilityRuleViewSet(viewsets.ModelViewSet):
    serializer_class = RuleSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        queryset = AvailabilityRule.objects.select_related("expert")
        if self.request.user.role != "admin":
            queryset = queryset.filter(expert__user=self.request.user) if self.request.user.role == "humai" else queryset.none()
        raw_id = self.request.query_params.get("expert_id")
        if raw_id is not None:
            expert_id = serializers.IntegerField(min_value=1).run_validation(raw_id)
            queryset = queryset.filter(expert_id=expert_id)
        return queryset.order_by("id")

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rule = mutate_rule(request.user, data=serializer.validated_data)
        return Response(self.get_serializer(rule).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        original = self.get_object()
        serializer = self.get_serializer(original, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        rule = mutate_rule(request.user, data=serializer.validated_data, original=original)
        return Response(self.get_serializer(rule).data)

    def destroy(self, request, *args, **kwargs):
        mutate_rule(request.user, original=self.get_object(), delete=True)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def generate(self, request, pk=None):
        rule = mutate_rule(request.user, original=self.get_object(), generate=True)
        return Response({"rule": self.get_serializer(rule).data, **rule.generation})

    @action(detail=True, methods=["get", "post"])
    def exceptions(self, request, pk=None):
        rule = self.get_object()
        if request.method == "GET":
            return Response(ExceptionSerializer(rule.exceptions.order_by("date"), many=True).data)
        serializer = ExceptionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        exception = change_exception(request.user, rule, data=serializer.validated_data)
        return Response(ExceptionSerializer(exception).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path=r"exceptions/(?P<exception_id>\d+)")
    def delete_exception(self, request, pk=None, exception_id=None):
        change_exception(request.user, self.get_object(), exception_id=exception_id)
        return Response(status=status.HTTP_204_NO_CONTENT)
