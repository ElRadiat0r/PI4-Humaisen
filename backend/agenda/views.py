


from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AvailabilitySlot, Appointment
from . import services
from .serializers import CancelSerializer, RescheduleSerializer, MatchingSerializer, AgendaQuerySerializer
from .serializers import ImmediateBookingSerializer, AlternativeQuerySerializer
from .alternatives import reschedule_alternatives
from django.utils import timezone
from datetime import timedelta
from .models import Consultation
from apps.experts.models import ExpertProfile, ExpertSkill
from django.db.models import Q, Exists, OuterRef, Prefetch
from .permissions import is_admin
from .serializers import (
    AvailabilitySlotSerializer,
    AppointmentSerializer,
)


class AvailabilityViewSet(viewsets.ModelViewSet):
    serializer_class = AvailabilitySlotSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = AvailabilitySlot.objects.select_related("expert")
        params = AgendaQuerySerializer(data=self.request.query_params)
        params.is_valid(raise_exception=True)
        expert_id = params.validated_data.get("expert_id")

        if expert_id:
            queryset = queryset.filter(expert_id=expert_id)

        return queryset

    def perform_create(self, serializer):
        serializer.instance = services.change_slot(self.request.user, serializer.validated_data)

    def perform_update(self, serializer):
        serializer.instance = services.change_slot(self.request.user, serializer.validated_data, serializer.instance)

    def perform_destroy(self, instance):
        services.change_slot(self.request.user, original=instance, delete=True)

    @action(detail=True, methods=["post"])
    def block(self, request, pk=None):
        slot = services.change_slot(request.user, {"is_available": False}, self.get_object())
        return Response(self.get_serializer(slot).data)

    @action(detail=True, methods=["post"])
    def unblock(self, request, pk=None):
        slot = services.change_slot(request.user, {"is_available": True}, self.get_object())
        return Response(self.get_serializer(slot).data)


class AppointmentViewSet(viewsets.ModelViewSet):
    serializer_class = AppointmentSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        queryset = Appointment.objects.select_related("slot", "expert", "project")
        if not is_admin(self.request.user):
            queryset = queryset.filter(Q(project__owner=self.request.user) | Q(expert__user=self.request.user))

        params = AgendaQuerySerializer(data=self.request.query_params)
        params.is_valid(raise_exception=True)
        expert_id = params.validated_data.get("expert_id")
        project_id = params.validated_data.get("project_id")

        if expert_id:
            queryset = queryset.filter(expert_id=expert_id)

        if project_id:
            queryset = queryset.filter(project_id=project_id)

        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        appointment = services.book(request.user, serializer.validated_data)
        return Response(self.get_serializer(appointment).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"])
    def immediate(self, request):
        serializer = ImmediateBookingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        appointment = services.book(request.user, serializer.validated_data, immediate=True)
        return Response(self.get_serializer(appointment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        data = CancelSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        appointment = services.change_appointment(request.user, self.get_object(), "cancel", reason=data.validated_data["reason"])
        return Response(self.get_serializer(appointment).data)

    @action(detail=True, methods=["post"])
    def reschedule(self, request, pk=None):
        data = RescheduleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        appointment = services.change_appointment(request.user, self.get_object(), "reschedule", slot_id=data.validated_data["slot_id"], starts_at=data.validated_data.get("starts_at"), ends_at=data.validated_data.get("ends_at"))
        return Response(self.get_serializer(appointment).data)

    @action(detail=True, methods=["get"])
    def alternatives(self, request, pk=None):
        data = AlternativeQuerySerializer(data=request.query_params)
        data.is_valid(raise_exception=True)
        return Response({"results": reschedule_alternatives(self.get_object(), data.validated_data)})


class MatchingAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = MatchingSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        params = data.validated_data
        now_mode = params["available_now"]
        start = timezone.now() if now_mode else params["starts_at"]
        end = start+timedelta(minutes=10) if now_mode else params["ends_at"]
        busy = Appointment.objects.filter(status=Appointment.Status.CONFIRMED,
            expert_id=OuterRef("expert_id"), starts_at__lt=end, ends_at__gt=start)
        available = AvailabilitySlot.objects.filter(is_available=True, starts_at__lte=start,
            ends_at__gte=end).annotate(has_booking=Exists(busy)).filter(has_booking=False)
        if "candidates" in params:
            available = available.filter(expert_id__in={item["expert_id"] for item in params["candidates"]})
        slot_ids = {}
        for expert_id, slot_id in available.values_list("expert_id", "pk"):
            slot_ids.setdefault(expert_id, []).append(slot_id)
        experts = ExpertProfile.objects.filter(is_active=True, verification_status="VERIFIED",
            level__gte=params["min_level"], pk__in=slot_ids).prefetch_related(Prefetch("expert_skills", queryset=ExpertSkill.objects.select_related("skill")))
        if now_mode:
            active_experts = Consultation.objects.filter(status=Consultation.Status.IN_PROGRESS).values("appointment__expert_id")
            experts = experts.exclude(pk__in=active_experts)
        if "candidates" in params:
            experts = experts.filter(pk__in={item["expert_id"] for item in params["candidates"]})
        required = set(params["required_skills"])
        results = []
        for expert in experts:
            skills = {item.skill.name.casefold() for item in expert.expert_skills.all()}
            if not required.issubset(skills):
                continue
            results.append({"expert_id": expert.pk,
                "slot_ids": slot_ids[expert.pk],
                "score": 70 + 20 + min(expert.years_experience, 10),
                "justification": "All required skills match; availability confirmed; expert verified."})
        results.sort(key=lambda result: (-result["score"], result["expert_id"]))
        response = {"results": results}
        if now_mode:
            response.update(server_time=start.isoformat(), ends_at=end.isoformat(), duration_minutes=10)
        return Response(response)
