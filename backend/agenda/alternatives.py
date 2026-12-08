"""Read-only proposals; the mutation revalidates the selected interval under locks."""
from django.utils import timezone
from .models import Appointment, AvailabilitySlot, Consultation
from .services import Conflict


def reschedule_alternatives(appointment, params):
    if appointment.status != "confirmed" or appointment.project.status != "SCHEDULED" or not Consultation.objects.filter(appointment=appointment, status="planned").exists():
        raise Conflict("Only a planned, scheduled appointment can be rescheduled.")
    expert = appointment.expert
    if not expert.is_active or not expert.is_verified:
        return []
    now = timezone.now()
    slots = AvailabilitySlot.objects.filter(expert=expert, is_available=True)
    if "starts_at" in params:
        slots = slots.filter(starts_at__lte=params["starts_at"], ends_at__gte=params["ends_at"])
    else:
        slots = slots.filter(starts_at__gt=now)
    busy = list(Appointment.objects.filter(expert=expert, status="confirmed", ends_at__gt=now).exclude(pk=appointment.pk).values_list("starts_at", "ends_at"))
    duration = appointment.ends_at-appointment.starts_at
    results = []
    for slot in slots.order_by("starts_at", "pk"):
        start = params.get("starts_at", slot.starts_at)
        end = params.get("ends_at", start+duration)
        if start <= now or start < slot.starts_at or end > slot.ends_at:
            continue
        if slot.pk == appointment.slot_id and start == appointment.starts_at and end == appointment.ends_at:
            continue
        if any(other_start < end and other_end > start for other_start, other_end in busy):
            continue
        results.append({"slot_id": slot.pk, "starts_at": start, "ends_at": end})
    return results
