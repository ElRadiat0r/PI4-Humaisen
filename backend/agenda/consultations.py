from django.db import transaction
from django.shortcuts import get_object_or_404
from django.db.models import Q
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from apps.projects.choices import ProjectStatus as S
from apps.projects.services import change_status
from .models import Appointment, Consultation
from .serializers import ConsultationSerializer
from .permissions import is_admin, own_expert
from .services import locked_context, Conflict
from .audit import record_event


@transaction.atomic
def transition_consultation(user, original, action):
    project, expert = locked_context(original.appointment.project_id, original.appointment.expert_id)
    appointment = get_object_or_404(Appointment.objects.select_for_update(), pk=original.appointment_id)
    consultation = get_object_or_404(Consultation.objects.select_for_update(), pk=original.pk)
    if not own_expert(user, expert):
        raise PermissionDenied("Only the assigned HumAI can start or complete this consultation.")
    if action == "start":
        if consultation.status == Consultation.Status.IN_PROGRESS:
            return consultation
        if consultation.status != Consultation.Status.PLANNED or appointment.status != Appointment.Status.CONFIRMED or project.status != S.SCHEDULED:
            raise Conflict("Only a planned consultation for a scheduled appointment can be started.")
        if Consultation.objects.filter(appointment__expert=expert, status=Consultation.Status.IN_PROGRESS).exclude(pk=consultation.pk).exists():
            raise Conflict("This expert already has another consultation in progress.")
        consultation.status = Consultation.Status.IN_PROGRESS
        consultation.started_at = timezone.now()
        change_status(project, S.IN_PROGRESS)
    else:
        if consultation.status == Consultation.Status.COMPLETED:
            return consultation
        if consultation.status != Consultation.Status.IN_PROGRESS or project.status != S.IN_PROGRESS:
            raise Conflict("Start the consultation before completing it.")
        consultation.status = Consultation.Status.COMPLETED
        consultation.completed_at = timezone.now()
        appointment.status = Appointment.Status.COMPLETED
        appointment.save(update_fields=["status", "updated_at"])
    consultation.save(update_fields=["status", "started_at", "completed_at"])
    from .notifications import invalidate_reminders
    invalidate_reminders(appointment)
    record_event(user, "consultation.started" if action == "start" else "consultation.completed", consultation, metadata={"status": consultation.status, "starts_at": appointment.starts_at, "ends_at": appointment.ends_at})
    return consultation


class ConsultationViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = ConsultationSerializer

    def get_queryset(self):
        queryset = Consultation.objects.select_related("appointment__project", "appointment__expert")
        if not is_admin(self.request.user):
            queryset = queryset.filter(Q(appointment__project__owner=self.request.user) | Q(appointment__expert__user=self.request.user))
        return queryset.order_by("-created_at")

    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        return Response(self.get_serializer(transition_consultation(request.user, self.get_object(), "start")).data)

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        return Response(self.get_serializer(transition_consultation(request.user, self.get_object(), "complete")).data)
