"""Agenda transactions: lock project, expert, appointment, then slot in that order."""
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError, PermissionDenied
from apps.experts.models import ExpertProfile
from apps.projects.models import Project
from apps.projects.choices import ProjectStatus as S
from apps.projects.services import change_status
from .models import Appointment, AvailabilitySlot
from .permissions import require_booking, is_admin, own_expert


class Conflict(APIException):
    status_code = 409
    default_detail = "The agenda changed; refresh and try again."


def locked_context(project_id, expert_id):
    project = Project.objects.select_for_update().get(pk=project_id)
    expert = ExpertProfile.objects.select_for_update().get(pk=expert_id)
    return project, expert


def ensure_slot(slot, expert, exclude=None):
    if slot.expert_id != expert.pk:
        raise ValidationError({"slot": "The slot belongs to another expert."})
    if not slot.is_available or slot.starts_at <= timezone.now():
        raise Conflict("The slot is blocked or already in the past.")
    if not expert.is_active or not expert.is_verified:
        raise Conflict("The expert must be active and verified.")
    busy = Appointment.objects.filter(expert=expert, status=Appointment.Status.CONFIRMED,
        slot__starts_at__lt=slot.ends_at, slot__ends_at__gt=slot.starts_at)
    if exclude:
        busy = busy.exclude(pk=exclude)
    if busy.exists():
        raise Conflict("The expert already has an overlapping appointment.")


@transaction.atomic
def book(user, data):
    project, expert = locked_context(data["project"].pk, data["expert"].pk)
    require_booking(user, project)
    if project.status != S.SUBMITTED or project.appointments.filter(status=Appointment.Status.CONFIRMED).exists():
        raise Conflict("A project can only be booked once, from its submitted state.")
    slot = AvailabilitySlot.objects.select_for_update().get(pk=data["slot"].pk)
    ensure_slot(slot, expert)
    appointment = Appointment.objects.create(project=project, expert=expert, slot=slot,
        consultation_id=data["consultation_id"])
    project.assigned_expert = expert
    project.save(update_fields=["assigned_expert", "updated_at"])
    change_status(project, S.MATCHED)
    change_status(project, S.SCHEDULED)
    return appointment


@transaction.atomic
def change_appointment(user, original, action, *, slot_id=None, reason=""):
    project, expert = locked_context(original.project_id, original.expert_id)
    appointment = Appointment.objects.select_for_update().get(pk=original.pk)
    if not (is_admin(user) or project.owner_id == user.pk or own_expert(user, expert)):
        raise PermissionDenied("This appointment is not yours.")
    if appointment.status != Appointment.Status.CONFIRMED or project.status != S.SCHEDULED:
        raise Conflict("Only a confirmed, scheduled appointment can be changed.")
    if action == "cancel":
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
        ensure_slot(slot, expert, exclude=appointment.pk)
        appointment.slot = slot
        appointment.save(update_fields=["slot", "updated_at"])
    return appointment
