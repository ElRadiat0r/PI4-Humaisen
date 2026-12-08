from datetime import timedelta
from unittest.mock import patch
from django.utils import timezone
from .tests import AgendaFixture
from .models import Appointment, Consultation
from apps.projects.models import Project


class ImmediateBookingTests(AgendaFixture):
    def setUp(self):
        super().setUp()
        self.now = timezone.now()
        self.slot.starts_at, self.slot.ends_at = self.now-timedelta(minutes=5), self.now+timedelta(minutes=45)
        self.slot.save()
        self.clock = patch("agenda.services.timezone.now", return_value=self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def search(self, **overrides):
        return self.client.post("/api/matching/", {"required_skills": ["Python"], "available_now": True, **overrides}, format="json")

    def reserve(self, **overrides):
        return self.client.post("/api/appointments/immediate/", {"project_id": self.project.pk, "expert_id": self.expert.pk, "slot": self.slot.pk, "required_skills": ["Python"], **overrides}, format="json")

    def test_available_now_and_booking_use_server_clock_for_exact_ten_minutes(self):
        search = self.search()
        self.assertEqual(search.status_code, 200)
        self.assertEqual(search.data["duration_minutes"], 10)
        self.assertEqual(search.data["server_time"], self.now.isoformat())
        self.assertEqual(search.data["results"][0]["expert_id"], self.expert.pk)
        booked = self.reserve(starts_at=(self.now+timedelta(days=5)).isoformat(), ends_at=(self.now+timedelta(days=9)).isoformat())
        self.assertEqual(booked.status_code, 201)
        appointment = Appointment.objects.get(pk=booked.data["id"])
        self.assertEqual(appointment.starts_at, self.now)
        self.assertEqual(appointment.ends_at-appointment.starts_at, timedelta(minutes=10))
        self.assertEqual(appointment.consultation.status, "planned")
        self.assertIsNone(appointment.consultation.started_at)

    def test_slot_must_cover_all_ten_minutes_and_be_open(self):
        self.slot.ends_at = self.now+timedelta(minutes=9)
        self.slot.save()
        self.assertEqual(self.search().data["results"], [])
        self.assertEqual(self.reserve().status_code, 409)
        self.slot.ends_at = self.now+timedelta(minutes=20)
        self.slot.is_available = False
        self.slot.save()
        self.assertEqual(self.search().data["results"], [])
        self.assertEqual(self.reserve().status_code, 409)

    def test_past_end_consultation_still_in_progress_blocks_now(self):
        project = Project.objects.create(owner=self.user, title="Overrun", description="Synthetic overrun fixture", status="IN_PROGRESS", assigned_expert=self.expert)
        appointment = Appointment.objects.create(project=project, expert=self.expert, slot=self.slot,
            starts_at=self.now-timedelta(hours=2), ends_at=self.now-timedelta(hours=1))
        Consultation.objects.create(appointment=appointment, status="in_progress", started_at=self.now-timedelta(hours=2))
        self.assertEqual(self.search().data["results"], [])
        self.assertEqual(self.reserve().status_code, 409)

    def test_booking_rechecks_skills_level_and_verification(self):
        self.assertEqual(self.search(min_level=1).status_code, 200)
        self.assertEqual(self.reserve(min_level=3).status_code, 409)
        self.assertEqual(self.reserve(required_skills=["Not a real skill"]).status_code, 409)
        self.expert.verification_status = "PENDING"
        self.expert.save()
        self.assertEqual(self.search().data["results"], [])
        self.assertEqual(self.reserve().status_code, 409)

    def test_busy_actual_window_is_excluded_and_cannot_be_reserved(self):
        project = Project.objects.create(owner=self.user, title="Busy", description="Synthetic busy fixture", status="SCHEDULED", assigned_expert=self.expert)
        appointment = Appointment.objects.create(project=project, expert=self.expert, slot=self.slot,
            starts_at=self.now+timedelta(minutes=5), ends_at=self.now+timedelta(minutes=15))
        Consultation.objects.create(appointment=appointment)
        self.assertEqual(self.search().data["results"], [])
        self.assertEqual(self.reserve().status_code, 409)

    def test_immediate_booking_keeps_project_ownership_checks(self):
        self.client.force_authenticate(self.expert.user)
        self.assertEqual(self.reserve().status_code, 403)
