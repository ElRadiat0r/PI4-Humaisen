from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.experts.models import ExpertProfile
from apps.projects.models import Project
from .models import Appointment, AvailabilitySlot, Notification


class NotificationAPITests(APITestCase):
    def test_rescheduling_to_same_slot_preserves_reminder_ids_and_read_state(self):
        now = self.starts_at-timedelta(minutes=30)
        reminders = self.reminders_at(now)
        self.client.post(f"/api/notifications/{reminders[0]['id']}/read/")
        before = list(Notification.objects.filter(recipient=self.owner).order_by("pk").values_list("pk", "read_at"))
        self.appointment.refresh_from_db()
        revision = self.appointment.reminder_revision
        response = self.client.post(f"/api/appointments/{self.appointment.pk}/reschedule/", {"slot_id": self.slot.pk}, format="json")
        self.assertEqual(response.status_code, 200)
        self.reminders_at(now)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.reminder_revision, revision)
        self.assertEqual(list(Notification.objects.filter(recipient=self.owner).order_by("pk").values_list("pk", "read_at")), before)

    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(email="reminder.client@test.test", role="client")
        self.expert_user = User.objects.create_user(email="reminder.expert@test.test", role="humai")
        self.other = User.objects.create_user(email="reminder.other@test.test", role="client")
        self.admin = User.objects.create_user(email="reminder.admin@test.test", role="admin")
        self.expert = ExpertProfile.objects.create(user=self.expert_user, verification_status="VERIFIED")
        self.project = Project.objects.create(owner=self.owner, title="Reminder test", description="Synthetic agenda reminder test", status="SUBMITTED")
        self.starts_at = timezone.now() + timedelta(days=4)
        self.slot = AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.starts_at, ends_at=self.starts_at + timedelta(hours=1))
        self.client.force_authenticate(self.owner)
        response = self.client.post("/api/appointments/", {"project_id": self.project.pk, "expert_id": self.expert.pk, "slot": self.slot.pk}, format="json")
        self.assertEqual(response.status_code, 201)
        self.appointment = Appointment.objects.get(pk=response.data["id"])

    def reminders_at(self, now, user=None):
        self.client.force_authenticate(user or self.owner)
        with patch("agenda.notifications.timezone.now", return_value=now):
            response = self.client.get("/api/notifications/")
        self.assertEqual(response.status_code, 200)
        return response.data

    def test_creation_on_access_and_both_thresholds_are_deduplicated(self):
        self.assertEqual(Notification.objects.count(), 0)
        self.assertEqual(self.reminders_at(self.starts_at - timedelta(hours=25)), [])
        first = self.reminders_at(self.starts_at - timedelta(hours=24))
        self.assertEqual([item["lead_minutes"] for item in first], [1440])
        self.assertEqual(len(self.reminders_at(self.starts_at - timedelta(hours=2))), 1)
        second = self.reminders_at(self.starts_at - timedelta(hours=1))
        self.assertEqual({item["lead_minutes"] for item in second}, {1440, 60})
        self.reminders_at(self.starts_at - timedelta(minutes=10))
        self.assertEqual(Notification.objects.filter(recipient=self.owner).count(), 2)

    def test_no_new_reminder_for_past_appointments(self):
        self.assertEqual(self.reminders_at(self.starts_at), [])
        self.assertEqual(self.reminders_at(self.starts_at + timedelta(hours=2)), [])
        self.assertEqual(Notification.objects.count(), 0)

    def test_only_the_two_recipients_get_their_own_rows(self):
        now = self.starts_at - timedelta(minutes=30)
        client_rows = self.reminders_at(now)
        expert_rows = self.reminders_at(now, self.expert_user)
        self.assertEqual(len(client_rows), 2)
        self.assertEqual(len(expert_rows), 2)
        self.assertTrue({row["id"] for row in client_rows}.isdisjoint({row["id"] for row in expert_rows}))
        for outsider in (self.other, self.admin):
            self.assertEqual(self.reminders_at(now, outsider), [])
            self.assertEqual(self.client.get(f"/api/notifications/{client_rows[0]['id']}/").status_code, 404)
            self.assertEqual(self.client.post(f"/api/notifications/{client_rows[0]['id']}/read/").status_code, 404)

    def test_mark_read_is_idempotent(self):
        now = self.starts_at - timedelta(hours=2)
        item = self.reminders_at(now)[0]
        url = f"/api/notifications/{item['id']}/read/"
        with patch("agenda.notifications.timezone.now", return_value=now):
            first = self.client.post(url)
        with patch("agenda.notifications.timezone.now", return_value=now + timedelta(minutes=5)):
            second = self.client.post(url)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data["read_at"], second.data["read_at"])

    def test_reschedule_invalidates_old_revision_and_recalculates(self):
        old = self.reminders_at(self.starts_at - timedelta(minutes=30))
        new_start = self.starts_at + timedelta(days=2)
        slot = AvailabilitySlot.objects.create(expert=self.expert, starts_at=new_start, ends_at=new_start + timedelta(hours=1))
        response = self.client.post(f"/api/appointments/{self.appointment.pk}/reschedule/", {"slot_id": slot.pk}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Notification.objects.filter(pk__in=[row["id"] for row in old], is_valid=True).exists())
        self.assertEqual(self.reminders_at(new_start - timedelta(hours=25)), [])
        current = self.reminders_at(new_start - timedelta(hours=23))
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["lead_minutes"], 1440)
        self.assertEqual(Notification.objects.get(pk=current[0]["id"]).revision, 1)

    def test_cancel_invalidates_reminders_and_stops_generation(self):
        now = self.starts_at - timedelta(minutes=30)
        self.reminders_at(now)
        response = self.client.post(f"/api/appointments/{self.appointment.pk}/cancel/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Notification.objects.filter(is_valid=True).exists())
        self.assertEqual(self.reminders_at(now), [])

    def test_consultation_start_and_completion_invalidate(self):
        now = self.starts_at - timedelta(minutes=30)
        self.reminders_at(now)
        self.client.force_authenticate(self.expert_user)
        consultation_id = self.appointment.consultation.pk
        self.assertEqual(self.client.post(f"/api/consultations/{consultation_id}/start/").status_code, 200)
        self.assertFalse(Notification.objects.filter(is_valid=True).exists())
        self.assertEqual(self.reminders_at(now), [])
        self.client.force_authenticate(self.expert_user)
        self.assertEqual(self.client.post(f"/api/consultations/{consultation_id}/complete/").status_code, 200)
        self.assertEqual(self.reminders_at(now, self.expert_user), [])

    def test_database_enforces_unique_recipient_revision_and_threshold(self):
        row = self.reminders_at(self.starts_at - timedelta(hours=2))[0]
        existing = Notification.objects.get(pk=row["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Notification.objects.create(appointment=self.appointment, recipient=self.owner,
                lead_minutes=existing.lead_minutes, revision=existing.revision,
                starts_at=self.starts_at, message="Duplicate must fail")

    def test_anonymous_access_is_rejected(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/notifications/").status_code, 401)
