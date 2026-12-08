"""Real PostgreSQL connections: SQLite cannot establish these locking guarantees."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import timedelta
from unittest import skipUnless
from django.db import connection, connections, close_old_connections
from django.test import TransactionTestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from apps.experts.models import ExpertProfile
from apps.projects.models import Project
from .models import Appointment, AvailabilitySlot


@skipUnless(connection.vendor == "postgresql", "Concurrency guarantees require PostgreSQL")
class AgendaConcurrencyTests(TransactionTestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user(email="parallel@test.test", role="admin")
        expert_user = User.objects.create_user(email="parallel.expert@test.test", role="humai")
        self.expert = ExpertProfile.objects.create(user=expert_user, verification_status="VERIFIED")
        self.projects = [Project.objects.create(owner=self.admin, title=f"Parallel {i}", description="A synthetic project for transaction checks.", status="SUBMITTED") for i in range(2)]
        start = timezone.now() + timedelta(days=4)
        self.slots = [AvailabilitySlot.objects.create(expert=self.expert, starts_at=start+timedelta(minutes=30*i), ends_at=start+timedelta(hours=1,minutes=30*i)) for i in range(2)]

    def payload(self, project, slot):
        return {"project_id": project.pk, "expert_id": slot.expert_id, "slot": slot.pk, "consultation_id": 1}

    def race(self, *requests):
        barrier = Barrier(len(requests))
        user_id = self.admin.pk
        def worker(request):
            close_old_connections()
            try:
                client = APIClient()
                actor = request[3] if len(request) > 3 else user_id
                client.force_authenticate(get_user_model().objects.get(pk=actor))
                barrier.wait(timeout=10)
                method, url, data = request[:3]
                response = getattr(client, method)(url, data, format="json")
                return response.status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            return list(pool.map(worker, requests))

    def test_same_slot_accepts_one_booking(self):
        results = self.race(*[("post", "/api/appointments/", self.payload(project, self.slots[0])) for project in self.projects])
        self.assertEqual(sorted(results), [201, 409])
        self.assertEqual(Appointment.objects.filter(status="confirmed").count(), 1)

    def test_overlapping_slots_accept_one_booking(self):
        results = self.race(*[("post", "/api/appointments/", self.payload(project, slot)) for project, slot in zip(self.projects, self.slots)])
        self.assertEqual(sorted(results), [201, 409])
        self.assertEqual(Appointment.objects.filter(status="confirmed").count(), 1)

    def test_same_project_cannot_book_two_experts(self):
        user = get_user_model().objects.create_user(email="second.parallel@test.test", role="humai")
        other = ExpertProfile.objects.create(user=user, verification_status="VERIFIED")
        other_slot = AvailabilitySlot.objects.create(expert=other, starts_at=self.slots[0].starts_at, ends_at=self.slots[0].ends_at)
        results = self.race(*[("post", "/api/appointments/", self.payload(self.projects[0], slot)) for slot in (self.slots[0], other_slot)])
        self.assertEqual(sorted(results), [201, 409])
        appointment = Appointment.objects.get(status="confirmed")
        self.projects[0].refresh_from_db()
        self.assertEqual(self.projects[0].assigned_expert_id, appointment.expert_id)

    def booked(self):
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.post("/api/appointments/", self.payload(self.projects[0], self.slots[0]), format="json")
        self.assertEqual(response.status_code, 201)
        return Appointment.objects.get(pk=response.data["id"])

    def test_cancel_racing_reschedule_never_resurrects(self):
        appointment = self.booked()
        url = f"/api/appointments/{appointment.pk}/"
        results = self.race(("post", url+"cancel/", {"reason": "Concurrent cancellation"}), ("post", url+"reschedule/", {"slot_id": self.slots[1].pk}))
        self.assertEqual(results[0], 200)
        self.assertIn(results[1], [200, 409])
        appointment.refresh_from_db()
        self.projects[0].refresh_from_db()
        self.assertEqual(appointment.status, "cancelled")
        self.assertEqual(self.projects[0].status, "SUBMITTED")
        self.assertIsNone(self.projects[0].assigned_expert_id)

    def test_block_racing_booking_never_leaves_booked_blocked_slot(self):
        results = self.race(("post", "/api/appointments/", self.payload(self.projects[0], self.slots[0])), ("patch", f"/api/availability/{self.slots[0].pk}/", {"is_available": False}))
        self.slots[0].refresh_from_db()
        booked = Appointment.objects.filter(slot=self.slots[0], status="confirmed").exists()
        self.assertIn(results, ([201, 409], [409, 200]))
        self.assertFalse(booked and not self.slots[0].is_available)

    def test_two_reschedules_keep_one_consistent_appointment(self):
        appointment = self.booked()
        other_slot = AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.slots[0].starts_at+timedelta(days=1), ends_at=self.slots[0].ends_at+timedelta(days=1))
        results = self.race(*[("post", f"/api/appointments/{appointment.pk}/reschedule/", {"slot_id": slot.pk}) for slot in (self.slots[1], other_slot)])
        self.assertEqual(results, [200, 200])
        appointment.refresh_from_db()
        self.assertIn(appointment.slot_id, [self.slots[1].pk, other_slot.pk])
        self.assertEqual(Appointment.objects.filter(status="confirmed").count(), 1)

    def test_start_racing_cancel_cannot_start_cancelled_consultation(self):
        appointment = self.booked()
        results = self.race(("post", f"/api/consultations/{appointment.consultation.pk}/start/", {}, self.expert.user_id), ("post", f"/api/appointments/{appointment.pk}/cancel/", {}))
        self.assertIn(results, ([200, 409], [409, 200]))
        appointment.refresh_from_db()
        self.projects[0].refresh_from_db()
        if results[0] == 200:
            self.assertEqual((appointment.status, appointment.consultation.status, self.projects[0].status), ("confirmed", "in_progress", "IN_PROGRESS"))
        else:
            self.assertEqual((appointment.status, appointment.consultation.status, self.projects[0].status), ("cancelled", "cancelled", "SUBMITTED"))

    def test_completion_racing_reschedule_keeps_started_consultation_fixed(self):
        appointment = self.booked()
        client = APIClient()
        client.force_authenticate(self.expert.user)
        self.assertEqual(client.post(f"/api/consultations/{appointment.consultation.pk}/start/").status_code, 200)
        results = self.race(("post", f"/api/consultations/{appointment.consultation.pk}/complete/", {}, self.expert.user_id), ("post", f"/api/appointments/{appointment.pk}/reschedule/", {"slot_id": self.slots[1].pk}))
        self.assertEqual(results, [200, 409])
        appointment.refresh_from_db()
        self.assertEqual((appointment.status, appointment.slot_id), ("completed", self.slots[0].pk))

    def test_simultaneous_reminder_polling_is_deduplicated(self):
        from .models import Notification
        from unittest.mock import patch
        self.booked()
        with patch("agenda.notifications.timezone.now", return_value=self.slots[0].starts_at-timedelta(minutes=30)):
            results = self.race(("get", "/api/notifications/", {}), ("get", "/api/notifications/", {}))
        self.assertEqual(results, [200, 200])
        self.assertEqual(Notification.objects.filter(recipient=self.admin).count(), 2)

    def test_mark_read_racing_cancel_has_no_deadlock_or_leaked_reminder(self):
        from .models import Notification
        from unittest.mock import patch
        appointment = self.booked()
        client = APIClient()
        client.force_authenticate(self.admin)
        with patch("agenda.notifications.timezone.now", return_value=self.slots[0].starts_at-timedelta(minutes=30)):
            reminders = client.get("/api/notifications/").data
            results = self.race(("post", f"/api/notifications/{reminders[0]['id']}/read/", {}), ("post", f"/api/appointments/{appointment.pk}/cancel/", {}))
        self.assertIn(results[0], [200, 404])
        self.assertEqual(results[1], 200)
        self.assertFalse(Notification.objects.filter(appointment=appointment, is_valid=True).exists())

    def test_simultaneous_rule_generation_creates_one_occurrence(self):
        from .models import AvailabilityRule
        from datetime import time
        day = self.slots[0].starts_at.date()
        rule = AvailabilityRule.objects.create(expert=self.expert, weekdays=[day.weekday()], start_time=time(9), end_time=time(10), date_from=day, date_to=day, timezone="UTC")
        results = self.race(("post", f"/api/availability-rules/{rule.pk}/generate/", {}), ("post", f"/api/availability-rules/{rule.pk}/generate/", {}))
        self.assertEqual(results, [200, 200])
        self.assertEqual(AvailabilitySlot.objects.filter(rule=rule).count(), 1)

    def test_adjacent_windows_on_same_slot_both_commit(self):
        middle = self.slots[0].starts_at+timedelta(minutes=30)
        first = {**self.payload(self.projects[0], self.slots[0]), "starts_at": self.slots[0].starts_at.isoformat(), "ends_at": middle.isoformat()}
        second = {**self.payload(self.projects[1], self.slots[0]), "starts_at": middle.isoformat(), "ends_at": self.slots[0].ends_at.isoformat()}
        self.assertEqual(self.race(("post", "/api/appointments/", first), ("post", "/api/appointments/", second)), [201, 201])
        self.assertEqual(Appointment.objects.filter(slot=self.slots[0], status="confirmed").count(), 2)

    def test_two_immediate_clients_cannot_claim_same_ten_minutes(self):
        from .models import AgendaAuditEvent
        from apps.experts.models import Skill, ExpertSkill
        from unittest.mock import patch
        now = timezone.now()
        self.slots[0].starts_at, self.slots[0].ends_at = now-timedelta(minutes=5), now+timedelta(minutes=45)
        self.slots[0].save()
        skill = Skill.objects.create(name="Concurrent skill")
        ExpertSkill.objects.create(expert=self.expert, skill=skill)
        requests = [("post", "/api/appointments/immediate/", {**self.payload(project, self.slots[0]), "required_skills": [skill.name]}) for project in self.projects]
        with patch("agenda.services.timezone.now", return_value=now):
            self.assertEqual(sorted(self.race(*requests)), [201, 409])
        appointment = Appointment.objects.get(status="confirmed")
        self.assertEqual((appointment.starts_at, appointment.ends_at), (now, now+timedelta(minutes=10)))
        self.assertEqual(AgendaAuditEvent.objects.filter(action="appointment.immediate").count(), 1)

    def test_immediate_booking_racing_overrun_completion_is_serialized(self):
        from .models import Consultation
        from apps.experts.models import Skill, ExpertSkill
        from unittest.mock import patch
        now = timezone.now()
        self.slots[0].starts_at, self.slots[0].ends_at = now-timedelta(minutes=5), now+timedelta(minutes=45)
        self.slots[0].save()
        skill = Skill.objects.create(name="Overrun skill")
        ExpertSkill.objects.create(expert=self.expert, skill=skill)
        self.projects[0].status = "IN_PROGRESS"
        self.projects[0].assigned_expert = self.expert
        self.projects[0].save()
        old = Appointment.objects.create(project=self.projects[0], expert=self.expert, slot=self.slots[0], starts_at=now-timedelta(hours=2), ends_at=now-timedelta(hours=1))
        consultation = Consultation.objects.create(appointment=old, status="in_progress", started_at=now-timedelta(hours=2))
        with patch("agenda.services.timezone.now", return_value=now):
            result = self.race(("post", "/api/appointments/immediate/", {**self.payload(self.projects[1], self.slots[0]), "required_skills": [skill.name]}), ("post", f"/api/consultations/{consultation.pk}/complete/", {}, self.expert.user_id))
        self.assertIn(result[0], [201, 409])
        self.assertEqual(result[1], 200)
        consultation.refresh_from_db()
        self.assertEqual(consultation.status, "completed")
        self.assertEqual(Consultation.objects.filter(status="in_progress").count(), 0)
