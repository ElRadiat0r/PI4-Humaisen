from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.experts.models import ExpertProfile
from .audit import record_event, safe_metadata
from .models import AgendaAuditEvent, Appointment, AvailabilitySlot
from .tests import AgendaFixture


class AgendaAuditTests(AgendaFixture):
    def test_rule_generation_exceptions_and_delete_are_recorded_without_reasons(self):
        self.client.force_authenticate(self.expert.user)
        body = {"expert_id": self.expert.pk, "weekdays": [self.start.weekday()], "date_from": self.start.date().isoformat(), "date_to": self.start.date().isoformat(), "start_time": "09:00", "end_time": "10:00", "timezone": "UTC"}
        response = self.client.post("/api/availability-rules/", body, format="json")
        self.assertEqual(response.status_code, 201)
        url = f"/api/availability-rules/{response.data['id']}/"
        exception = self.client.post(url+"exceptions/", {"date": self.start.date().isoformat(), "reason": "Do not copy this private reason"}, format="json")
        self.assertEqual(exception.status_code, 201)
        self.assertEqual(self.client.delete(url+f"exceptions/{exception.data['id']}/").status_code, 204)
        self.assertEqual(self.client.delete(url).status_code, 204)
        actions = set(AgendaAuditEvent.objects.values_list("action", flat=True))
        self.assertTrue({"rule.created", "rule.deleted", "availability.generated", "availability.deleted", "exception.created", "exception.deleted"}.issubset(actions))
        self.assertNotIn("Do not copy this private reason", str(list(AgendaAuditEvent.objects.values("metadata"))))

    def test_failed_rule_audit_rolls_back_rule_and_generated_slots(self):
        from .models import AvailabilityRule
        self.client.force_authenticate(self.expert.user)
        slots = AvailabilitySlot.objects.count()
        body = {"expert_id": self.expert.pk, "weekdays": [self.start.weekday()], "date_from": self.start.date().isoformat(), "date_to": self.start.date().isoformat(), "start_time": "09:00", "end_time": "10:00", "timezone": "UTC"}
        with patch("agenda.audit.AgendaAuditEvent.objects.create", side_effect=RuntimeError("Audit unavailable")):
            with self.assertRaises(RuntimeError):
                self.client.post("/api/availability-rules/", body, format="json")
        self.assertEqual(AvailabilityRule.objects.count(), 0)
        self.assertEqual(AvailabilitySlot.objects.count(), slots)
        self.assertEqual(AgendaAuditEvent.objects.count(), 0)

    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.owner = User.objects.create_user(email="history.client@test.test", role="client")
        self.stranger = User.objects.create_user(email="history.stranger@test.test", role="client")
        other_user = User.objects.create_user(email="history.otherexpert@test.test", role="humai")
        self.other_expert = ExpertProfile.objects.create(user=other_user, verification_status="VERIFIED")
        self.project.owner = self.owner
        self.project.save(update_fields=["owner"])

    def book(self):
        self.client.force_authenticate(self.owner)
        created = self.create_appointment()
        self.assertEqual(created.status_code, 201)
        return Appointment.objects.get(pk=created.data["id"])

    def test_only_real_mutations_create_events(self):
        self.assertEqual(AgendaAuditEvent.objects.count(), 0)
        appointment = self.book()
        events = AgendaAuditEvent.objects.filter(appointment=appointment)
        self.assertTrue(events.exists())
        event = events.latest("created_at")
        self.assertEqual((event.actor_id, event.expert_id, event.object_type), (self.owner.pk, self.expert.pk, "appointment"))
        self.assertNotIn("min_level", event.metadata)

    def test_safe_metadata_excludes_private_text_and_request_secrets(self):
        now = timezone.now()
        metadata = safe_metadata({
            "starts_at": now, "ends_at": now+timedelta(hours=1), "date": now.date(),
            "slot_id": self.slot.pk, "status": "confirmed", "generated_count": 4,
            "is_active": True, "changed_fields": ["note", "starts_at", "password", "email"],
            "min_level": 2, "note": "private expert note", "reason": "private reason",
            "password": "NeverStoreMe", "access_token": "secret jwt", "email": "private@test.test",
        })
        self.assertEqual(metadata["starts_at"], now.isoformat())
        self.assertEqual(metadata["date"], now.date().isoformat())
        self.assertEqual(metadata["changed_fields"], ["note", "starts_at"])
        self.assertEqual(metadata["min_level"], 2)
        self.assertFalse({"note", "reason", "password", "access_token", "email"} & metadata.keys())
        self.assertEqual(safe_metadata({"starts_at": "private text", "slot_id": True, "min_level": 99, "status": "Bearer token"}), {})

    def test_clients_see_own_appointment_events_not_expert_private_operations(self):
        appointment = self.book()
        with transaction.atomic():
            private = record_event(self.expert.user, "availability.updated", self.slot,
                expert_id=self.expert.pk, metadata={"changed_fields": ["note"]})
            other_slot = AvailabilitySlot.objects.create(expert=self.other_expert, starts_at=self.start, ends_at=self.end)
            other = record_event(self.other_expert.user, "availability.updated", other_slot,
                expert_id=self.other_expert.pk, metadata={"is_active": False})
        self.client.force_authenticate(self.owner)
        rows = self.client.get("/api/agenda-history/")
        self.assertEqual(rows.status_code, 200)
        self.assertTrue(rows.data)
        self.assertTrue(all(row["appointment_id"] == appointment.pk for row in rows.data))
        self.assertNotIn(private.pk, [row["id"] for row in rows.data])
        self.assertEqual(self.client.get(f"/api/agenda-history/{private.pk}/").status_code, 404)
        self.client.force_authenticate(self.stranger)
        self.assertEqual(self.client.get("/api/agenda-history/").data, [])
        self.client.force_authenticate(self.expert.user)
        expert_rows = self.client.get("/api/agenda-history/").data
        self.assertIn(private.pk, [row["id"] for row in expert_rows])
        self.assertNotIn(other.pk, [row["id"] for row in expert_rows])
        self.client.force_authenticate(self.user)  # Fixture administrator.
        admin_rows = self.client.get("/api/agenda-history/").data
        self.assertIn(other.pk, [row["id"] for row in admin_rows])

    def test_history_is_read_only_and_query_filters_are_validated(self):
        appointment = self.book()
        self.client.force_authenticate(self.user)
        event = AgendaAuditEvent.objects.filter(appointment=appointment).first()
        self.assertEqual(self.client.post("/api/agenda-history/", {}, format="json").status_code, 405)
        url = f"/api/agenda-history/{event.pk}/"
        self.assertEqual(self.client.patch(url, {"action": "forged"}, format="json").status_code, 405)
        self.assertEqual(self.client.delete(url).status_code, 405)
        for query in ("appointment_id=bad", "expert_id=0", "object_type=unknown"):
            self.assertEqual(self.client.get("/api/agenda-history/?"+query).status_code, 400)
        self.assertEqual(self.client.get(f"/api/agenda-history/?appointment_id={appointment.pk}").status_code, 200)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/agenda-history/").status_code, 401)

    def test_conflicting_mutation_adds_no_event(self):
        self.book()
        count = AgendaAuditEvent.objects.count()
        self.assertEqual(self.create_appointment().status_code, 409)
        self.assertEqual(AgendaAuditEvent.objects.count(), count)

    def test_repeated_consultation_start_is_not_a_second_event(self):
        appointment = self.book()
        self.client.force_authenticate(self.expert.user)
        url = f"/api/consultations/{appointment.consultation.pk}/start/"
        self.assertEqual(self.client.post(url).status_code, 200)
        count = AgendaAuditEvent.objects.count()
        self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(AgendaAuditEvent.objects.count(), count)

    def test_repeated_block_unblock_and_same_reschedule_are_not_extra_events(self):
        self.client.force_authenticate(self.expert.user)
        url = f"/api/availability/{self.slot.pk}/"
        self.assertEqual(self.client.post(url+"block/").status_code, 200)
        count = AgendaAuditEvent.objects.count()
        self.assertEqual(self.client.post(url+"block/").status_code, 200)
        self.assertEqual(AgendaAuditEvent.objects.count(), count)
        self.assertEqual(self.client.post(url+"unblock/").status_code, 200)
        count = AgendaAuditEvent.objects.count()
        self.assertEqual(self.client.post(url+"unblock/").status_code, 200)
        self.assertEqual(AgendaAuditEvent.objects.count(), count)
        appointment = self.book()
        count = AgendaAuditEvent.objects.count()
        self.assertEqual(self.client.post(f"/api/appointments/{appointment.pk}/reschedule/", {"slot_id": self.slot.pk}, format="json").status_code, 200)
        self.assertEqual(AgendaAuditEvent.objects.count(), count)

    def test_failed_audit_write_rolls_back_the_business_mutation(self):
        self.client.force_authenticate(self.expert.user)
        initial = self.slot.note
        count = AgendaAuditEvent.objects.count()
        with patch("agenda.audit.AgendaAuditEvent.objects.create", side_effect=RuntimeError("Audit storage unavailable")):
            with self.assertRaises(RuntimeError):
                self.client.patch(f"/api/availability/{self.slot.pk}/", {"note": "Should roll back"}, format="json")
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.note, initial)
        self.assertEqual(AgendaAuditEvent.objects.count(), count)
