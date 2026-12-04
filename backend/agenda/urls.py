
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .notifications import NotificationViewSet

from .consultations import ConsultationViewSet
from .views import (
    AvailabilityViewSet,
    AppointmentViewSet,
    MatchingAPIView,
)

from .recurrence import AvailabilityRuleViewSet

router = DefaultRouter()
router.register("notifications", NotificationViewSet, basename="notification")
router.register("availability-rules", AvailabilityRuleViewSet, basename="availability-rule")
router.register("availability", AvailabilityViewSet, basename="availability")
router.register("appointments", AppointmentViewSet, basename="appointments")

router.register("consultations", ConsultationViewSet, basename="consultation")

urlpatterns = [
    path("", include(router.urls)),
    path("matching/", MatchingAPIView.as_view(), name="matching"),
]
