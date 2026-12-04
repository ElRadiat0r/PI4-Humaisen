"""In-app reminders materialized when their recipient opens/polls the app.

No worker, e-mail, push or external provider is used. A closed application cannot
receive these reminders. The appointment lock serializes generation with agenda
changes; the unique constraint is a final guard against duplicate rows.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Appointment, Consultation, Notification


LEAD_MINUTES = (1440, 60)


def invalidate_reminders(appointment):
    """Caller holds the appointment lock inside its agenda transaction."""
    appointment.reminder_revision += 1
    appointment.save(update_fields=["reminder_revision", "updated_at"])
    Notification.objects.filter(appointment=appointment, is_valid=True).update(is_valid=False)


@transaction.atomic
def generate_due_reminders(user):
    now = timezone.now()
    candidates = Appointment.objects.filter(
        Q(project__owner_id=user.pk) | Q(expert__user_id=user.pk),
        status=Appointment.Status.CONFIRMED,
        slot__starts_at__gt=now,
        slot__starts_at__lte=now + timedelta(days=1),
    ).order_by("pk").values_list("pk", flat=True)
    for pk in list(candidates):
        appointment = Appointment.objects.select_for_update().filter(pk=pk).first()
        if appointment is None or appointment.status != Appointment.Status.CONFIRMED:
            continue
        now = timezone.now()
        project, expert, slot = appointment.project, appointment.expert, appointment.slot
        # Re-read after the appointment lock, rather than trusting the initial
        # candidates query, which can precede a reschedule/cancel/start.
        if user.pk not in {project.owner_id, expert.user_id} or project.status != "SCHEDULED":
            continue
        if not Consultation.objects.filter(
            appointment=appointment, status=Consultation.Status.PLANNED
        ).exists():
            continue
        starts_at = slot.starts_at
        if starts_at <= now:
            continue
        for lead in LEAD_MINUTES:
            if now < starts_at - timedelta(minutes=lead):
                continue
            label = "24 h" if lead == 1440 else "1 h"
            Notification.objects.get_or_create(
                appointment=appointment,
                recipient=user,
                lead_minutes=lead,
                revision=appointment.reminder_revision,
                defaults={
                    "starts_at": starts_at,
                    "message": f"Rappel {label} : rendez-vous pour « {project.title} » le {starts_at.isoformat()}.",
                },
            )


class NotificationSerializer(serializers.ModelSerializer):
    project_id = serializers.IntegerField(source="appointment.project_id", read_only=True)

    class Meta:
        model = Notification
        fields = ["id", "appointment", "project_id", "starts_at", "lead_minutes", "message", "read_at", "created_at"]
        read_only_fields = fields


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = NotificationSerializer

    def get_queryset(self):
        # Administrators get no bypass: reminders belong to one recipient.
        return Notification.objects.filter(
            recipient=self.request.user, is_valid=True
        ).select_related("appointment").order_by("-created_at", "-pk")

    def list(self, request, *args, **kwargs):
        generate_due_reminders(request.user)
        return super().list(request, *args, **kwargs)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def read(self, request, pk=None):
        notification = get_object_or_404(self.get_queryset().select_for_update(of=("self",)), pk=pk)
        if notification.read_at is None:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at"])
        return Response(self.get_serializer(notification).data)
