from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import ConsultationViewSet, livekit_webhook

router = SimpleRouter()
router.register("consultations", ConsultationViewSet, basename="consultation")

urlpatterns = [path("webhooks/livekit/", livekit_webhook, name="livekit-webhook"), *router.urls]
