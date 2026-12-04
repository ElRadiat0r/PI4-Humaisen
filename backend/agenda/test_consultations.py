from .tests import AgendaFixture
from .models import Consultation, Appointment
from django.contrib.auth import get_user_model


class ConsultationLifecycleTests(AgendaFixture):
    def setUp(self):
        super().setUp()
        self.created = self.create_appointment()
        self.consultation = Consultation.objects.get(appointment_id=self.created.data["id"])
        self.url = f"/api/consultations/{self.consultation.pk}/"

    def test_real_consultation_id_and_no_legacy_value_for_new_booking(self):
        self.assertEqual(self.created.data["consultation_id"], self.consultation.pk)
        self.assertIsNone(self.created.data["legacy_consultation_id"])
        self.assertIsNone(self.consultation.started_at)

    def test_only_assigned_expert_can_start(self):
        self.assertEqual(self.client.post(self.url+"start/").status_code, 403)
        other = get_user_model().objects.create_user(email="unrelatedconsult@test.test", role="humai")
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_start_complete_are_idempotent_and_keep_project_in_progress(self):
        self.client.force_authenticate(self.expert.user)
        self.assertEqual(self.client.post(self.url+"complete/").status_code, 409)
        started = self.client.post(self.url+"start/")
        self.assertEqual(started.status_code, 200)
        self.assertEqual(started.data["started_at"], self.client.post(self.url+"start/").data["started_at"])
        self.project.refresh_from_db()
        self.assertEqual(self.project.status, "IN_PROGRESS")
        appointment_url = f"/api/appointments/{self.consultation.appointment_id}/"
        self.assertEqual(self.client.post(appointment_url+"cancel/").status_code, 409)
        self.assertEqual(self.client.post(appointment_url+"reschedule/", {"slot_id": self.slot.pk}, format="json").status_code, 409)
        completed = self.client.post(self.url+"complete/")
        self.assertEqual(completed.status_code, 200)
        self.assertEqual(completed.data["completed_at"], self.client.post(self.url+"complete/").data["completed_at"])
        self.project.refresh_from_db()
        self.assertEqual(self.project.status, "IN_PROGRESS")
        self.assertEqual(Appointment.objects.get(pk=self.consultation.appointment_id).status, "completed")

    def test_cancellation_cancels_the_planned_consultation(self):
        self.client.post(f"/api/appointments/{self.consultation.appointment_id}/cancel/")
        self.consultation.refresh_from_db()
        self.assertEqual(self.consultation.status, "cancelled")
        self.assertIsNone(self.consultation.started_at)

    def test_reschedule_preserves_same_consultation(self):
        from .models import AvailabilitySlot
        from datetime import timedelta
        other = AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.start+timedelta(days=1), ends_at=self.end+timedelta(days=1))
        self.client.post(f"/api/appointments/{self.consultation.appointment_id}/reschedule/", {"slot_id": other.pk}, format="json")
        self.assertEqual(Consultation.objects.get(appointment_id=self.consultation.appointment_id).pk, self.consultation.pk)
