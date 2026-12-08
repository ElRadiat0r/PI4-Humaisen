"""Agenda transactions: lock project, expert, appointment, then slot in that order."""
from django.db import transaction
from datetime import timedelta
from django.utils import timezone
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, ValidationError, PermissionDenied
from apps.experts.models import ExpertProfile
from apps.projects.models import Project
from apps.projects.choices import ProjectStatus as S
from apps.projects.services import change_status
from .models import Appointment, AvailabilitySlot, Consultation
from .permissions import require_booking, require_expert, is_admin, own_expert
from .audit import record_event


class Conflict(APIException):
    status_code = 409
    default_detail = "The agenda changed; refresh and try again."


def locked_context(project_id, expert_id):
    project = get_object_or_404(Project.objects.select_for_update(), pk=project_id)
    expert = get_object_or_404(ExpertProfile.objects.select_for_update(), pk=expert_id)
    return project, expert


def ensure_slot(slot, expert, exclude=None, *, start=None, end=None, allow_now=False):
    start = start if start is not None else slot.starts_at
    end = end if end is not None else slot.ends_at
    if slot.expert_id != expert.pk:
        raise ValidationError({"slot": "The slot belongs to another expert."})
    if end <= start or start < slot.starts_at or end > slot.ends_at:
        raise ValidationError({"ends_at": "The appointment must fit entirely inside the availability slot."})
    if not slot.is_available or (not allow_now and start <= timezone.now()):
        raise Conflict("The slot is blocked or the requested start is in the past.")
    if not expert.is_active or not expert.is_verified:
        raise Conflict("The expert must be active and verified.")
    busy = Appointment.objects.filter(expert=expert, status=Appointment.Status.CONFIRMED,
        starts_at__lt=end, ends_at__gt=start)
    if exclude:
        busy = busy.exclude(pk=exclude)
    if busy.exists():
        raise Conflict("The expert already has an overlapping appointment.")
    return start, end


@transaction.atomic
def book(user, data, *, immediate=False):
    project, expert = locked_context(data["project"].pk, data["expert"].pk)
    require_booking(user, project)
    if project.status != S.SUBMITTED or project.appointments.filter(status=Appointment.Status.CONFIRMED).exists():
        raise Conflict("A project can only be booked once, from its submitted state.")
    slot = get_object_or_404(AvailabilitySlot.objects.select_for_update(), pk=data["slot"].pk)
    if immediate:
        if expert.level < data["min_level"]:
            raise Conflict("The expert no longer satisfies the minimum level.")
        skills = {item.skill.name.casefold() for item in expert.expert_skills.select_related("skill")}
        if not set(data["required_skills"]).issubset(skills):
            raise Conflict("The expert no longer satisfies the required skills.")
        if Consultation.objects.filter(appointment__expert=expert, status=Consultation.Status.IN_PROGRESS).exists():
            raise Conflict("The expert has a consultation in progress, including a possible overrun.")
        start = timezone.now()
        end = start + timedelta(minutes=10)
        if start < slot.starts_at or end > slot.ends_at:
            raise Conflict("The availability no longer covers the next ten minutes.")
    else:
        start, end = data.get("starts_at"), data.get("ends_at")
    start, end = ensure_slot(slot, expert, start=start, end=end, allow_now=immediate)
    appointment = Appointment.objects.create(project=project, expert=expert, slot=slot, starts_at=start, ends_at=end)
    consultation = Consultation.objects.create(appointment=appointment)
    record_event(user, "consultation.created", consultation, metadata={"status": consultation.status})
    project.assigned_expert = expert
    project.save(update_fields=["assigned_expert", "updated_at"])
    change_status(project, S.MATCHED)
    change_status(project, S.SCHEDULED)
    record_event(user, "appointment.immediate" if immediate else "appointment.booked", appointment, metadata={"starts_at": start, "ends_at": end, "slot_id": slot.pk, "status": appointment.status, "min_level": data["min_level"] if immediate else None})
    return appointment


@transaction.atomic
def change_appointment(user, original, action, *, slot_id=None, reason="", starts_at=None, ends_at=None):
    project, expert = locked_context(original.project_id, original.expert_id)
    appointment = get_object_or_404(Appointment.objects.select_for_update(), pk=original.pk)
    if not (is_admin(user) or project.owner_id == user.pk or own_expert(user, expert)):
        raise PermissionDenied("This appointment is not yours.")
    if appointment.status != Appointment.Status.CONFIRMED or project.status != S.SCHEDULED:
        raise Conflict("Only a confirmed, scheduled appointment can be changed.")
    if action == "cancel":
        consultation = Consultation.objects.select_for_update().get(appointment=appointment)
        consultation.status = Consultation.Status.CANCELLED
        consultation.save(update_fields=["status"])
        record_event(user, "consultation.cancelled", consultation, metadata={"status": consultation.status})
        appointment.status = Appointment.Status.CANCELLED
        appointment.cancellation_reason = reason
        appointment.save(update_fields=["status", "cancellation_reason", "updated_at"])
        change_status(project, S.MATCHED)
        change_status(project, S.SUBMITTED)
        project.assigned_expert = None
        project.save(update_fields=["assigned_expert", "updated_at"])
    elif action == "reschedule":
        slot = AvailabilitySlot.objects.select_for_update().filter(pk=slot_id).first()
        if slot is None:
            from rest_framework.exceptions import NotFound
            raise NotFound("Slot not found.")
        start, end = ensure_slot(slot, expert, exclude=appointment.pk, start=starts_at, end=ends_at)
        if slot.pk == appointment.slot_id and start == appointment.starts_at and end == appointment.ends_at:
            return appointment
        appointment.slot = slot
        appointment.starts_at, appointment.ends_at = start, end
        appointment.save(update_fields=["slot", "starts_at", "ends_at", "updated_at"])
    from .notifications import invalidate_reminders
    invalidate_reminders(appointment)
    record_event(user, "appointment.cancelled" if action == "cancel" else "appointment.rescheduled", appointment, metadata={"starts_at": appointment.starts_at, "ends_at": appointment.ends_at, "slot_id": appointment.slot_id, "status": appointment.status})
    return appointment


@transaction.atomic
def change_slot(user, data=None, original=None, delete=False):
    data = data or {}
    expert_id = original.expert_id if original else data["expert"].pk
    expert = get_object_or_404(ExpertProfile.objects.select_for_update(), pk=expert_id)
    require_expert(user, expert)
    slot = get_object_or_404(AvailabilitySlot.objects.select_for_update(), pk=original.pk) if original else None
    if slot and "expert" in data and data["expert"].pk != slot.expert_id:
        raise ValidationError({"expert_id": "The expert of a slot is immutable; create another slot."})
    if delete:
        if slot.appointments.exists():
            raise Conflict("A slot with appointment history must be retained.")
        record_event(user, "availability.deleted", slot, metadata={"starts_at": slot.starts_at, "ends_at": slot.ends_at})
        slot.delete()
        return
    if "is_available" in data:
        if slot and data["is_available"] and slot.rule_id:
            from zoneinfo import ZoneInfo
            rule = slot.rule
            day = slot.starts_at.astimezone(ZoneInfo(rule.timezone)).date()
            if not rule.is_active or rule.exceptions.filter(date=day).exists():
                raise Conflict("Reactivate the availability rule or remove its date exception first.")
        data["manual_blocked"] = not data["is_available"]
    if slot and slot.appointments.filter(status=Appointment.Status.CONFIRMED).exists():
        if any(key in data and data[key] != getattr(slot, key) for key in ("starts_at", "ends_at", "is_available")):
            raise Conflict("A booked slot cannot be moved or blocked. Reschedule/cancel its appointment first.")
    start = data.get("starts_at", getattr(slot, "starts_at", None))
    end = data.get("ends_at", getattr(slot, "ends_at", None))
    if not start or not end or end <= start:
        raise ValidationError({"ends_at": "The end time must be after the start time."})
    if start <= timezone.now():
        raise ValidationError({"starts_at": "Availability must be in the future."})
    duplicate = AvailabilitySlot.objects.filter(expert=expert, starts_at=start, ends_at=end)
    if slot:
        duplicate = duplicate.exclude(pk=slot.pk)
    if duplicate.exists():
        raise Conflict("This availability already exists.")
    if slot is None:
        slot = AvailabilitySlot.objects.create(**data)
        record_event(user, "availability.created", slot, metadata={"starts_at": slot.starts_at, "ends_at": slot.ends_at, "is_active": slot.is_available})
        return slot
    changed = [key for key, value in data.items() if getattr(slot, key) != value]
    if not changed:
        return slot
    for key, value in data.items():
        setattr(slot, key, value)
    slot.save()
    action = "availability.updated"
    if set(changed).issubset({"is_available", "manual_blocked"}):
        action = "availability.unblocked" if slot.is_available else "availability.blocked"
    record_event(user, action, slot, metadata={"changed_fields": changed, "starts_at": slot.starts_at, "ends_at": slot.ends_at, "is_active": slot.is_available})
    return slot
