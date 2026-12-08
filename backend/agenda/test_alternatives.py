from datetime import timedelta
from django.contrib.auth import get_user_model
from .tests import AgendaFixture
from .models import Appointment, AvailabilitySlot, Consultation
from apps.projects.models import Project


class RescheduleAlternativeTests(AgendaFixture):
    def setUp(self):
        super().setUp()
        response = self.client.post("/api/appointments/", {"project_id": self.project.pk, "expert_id": self.expert.pk, "slot": self.slot.pk,
            "starts_at": self.start.isoformat(), "ends_at": (self.start+timedelta(minutes=20)).isoformat()}, format="json")
        self.appointment = Appointment.objects.get(pk=response.data["id"])
        self.url = f"/api/appointments/{self.appointment.pk}/alternatives/"

    def test_self_does_not_conflict_with_replacement_window_inside_same_slot(self):
        params = {"starts_at": (self.start+timedelta(minutes=10)).isoformat(), "ends_at": (self.start+timedelta(minutes=30)).isoformat()}
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"][0]["slot_id"], self.slot.pk)
        option = response.data["results"][0]
        mutation = self.client.post(f"/api/appointments/{self.appointment.pk}/reschedule/", option, format="json")
        self.assertEqual(mutation.status_code, 200)

    def test_other_actual_appointment_excludes_conflicting_alternatives(self):
        project = Project.objects.create(owner=self.user, title="Other", description="Another synthetic appointment", status="SCHEDULED", assigned_expert=self.expert)
        appointment = Appointment.objects.create(project=project, expert=self.expert, slot=self.slot,
            starts_at=self.start+timedelta(minutes=30), ends_at=self.end)
        Consultation.objects.create(appointment=appointment)
        response = self.client.get(self.url, {"starts_at": (self.start+timedelta(minutes=25)).isoformat(), "ends_at": (self.start+timedelta(minutes=45)).isoformat()})
        self.assertEqual(response.data["results"], [])

    def test_default_preserves_duration_and_excludes_blocked_short_or_current_option(self):
        future = AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.start+timedelta(days=1), ends_at=self.end+timedelta(days=1))
        AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.start+timedelta(days=2), ends_at=self.start+timedelta(days=2,minutes=10))
        AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.start+timedelta(days=3), ends_at=self.end+timedelta(days=3), is_available=False)
        response = self.client.get(self.url)
        self.assertEqual([item["slot_id"] for item in response.data["results"]], [future.pk])
        option = response.data["results"][0]
        self.assertEqual(option["ends_at"]-option["starts_at"], timedelta(minutes=20))

    def test_privacy_invalid_parameters_and_cancelled_state(self):
        for params in ({"starts_at": self.start.isoformat()}, {"starts_at": "bad", "ends_at": "bad"}):
            self.assertEqual(self.client.get(self.url, params).status_code, 400)
        user = get_user_model().objects.create_user(email="alternatives.other@test.test", role="client")
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_authenticate(self.user)
        self.client.post(f"/api/appointments/{self.appointment.pk}/cancel/")
        self.assertEqual(self.client.get(self.url).status_code, 409)
