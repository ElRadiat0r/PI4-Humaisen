from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase, APIClient

from apps.experts.models import ExpertProfile
from apps.projects.models import Project
from .models import Appointment, AvailabilitySlot, AvailabilityRule, AvailabilityException


class WeeklyRuleTests(APITestCase):
    def test_manual_block_survives_exception_add_and_remove_without_history(self):
        response = self.create()
        rule = AvailabilityRule.objects.get(pk=response.data["id"])
        slot = rule.slots.order_by("starts_at").first()
        self.assertEqual(self.client.post(f"/api/availability/{slot.pk}/block/").status_code, 200)
        exception = self.client.post(f"/api/availability-rules/{rule.pk}/exceptions/", {"date": "2027-01-04"}, format="json")
        self.assertEqual(exception.status_code, 201)
        self.assertEqual(self.client.post(f"/api/availability/{slot.pk}/unblock/").status_code, 409)
        self.assertEqual(self.client.delete(f"/api/availability-rules/{rule.pk}/exceptions/{exception.data['id']}/").status_code, 204)
        slot.refresh_from_db()
        self.assertTrue(slot.manual_blocked)
        self.assertFalse(slot.is_available)

    def setUp(self):
        self.clock = patch("agenda.recurrence.timezone.now", return_value=datetime(2027, 1, 4, tzinfo=dt_timezone.utc))
        self.clock.start()
        self.addCleanup(self.clock.stop)
        User = get_user_model()
        self.owner = User.objects.create_user(email="rule.expert@test.test", role="humai")
        self.expert = ExpertProfile.objects.create(user=self.owner, verification_status="VERIFIED", timezone="Europe/Paris")
        self.client.force_authenticate(self.owner)
        self.body = {"expert_id": self.expert.pk, "weekdays": [0], "start_time": "09:00", "end_time": "10:00"}

    def create(self, **overrides):
        return self.client.post("/api/availability-rules/", {**self.body, **overrides}, format="json")

    def booked_rule(self):
        response = self.create()
        self.assertEqual(response.status_code, 201)
        rule = AvailabilityRule.objects.get(pk=response.data["id"])
        slot = rule.slots.order_by("starts_at").first()
        user = get_user_model().objects.create_user(email="rule.client@test.test", role="client")
        project = Project.objects.create(owner=user, title="Rule booking", description="An actual synthetic test project", status="SUBMITTED")
        client = APIClient()
        client.force_authenticate(user)
        booked = client.post("/api/appointments/", {"project_id": project.pk, "expert_id": self.expert.pk, "slot": slot.pk}, format="json")
        self.assertEqual(booked.status_code, 201)
        return rule, slot, Appointment.objects.get(pk=booked.data["id"])

    def test_defaults_four_weeks_expert_zone_and_idempotent_generation(self):
        response = self.create()
        self.assertEqual(response.status_code, 201)
        self.assertEqual((response.data["timezone"], response.data["date_from"], response.data["date_to"]), ("Europe/Paris", "2027-01-04", "2027-01-31"))
        self.assertEqual(response.data["generation"]["created"], 4)
        slot_ids = list(AvailabilitySlot.objects.values_list("pk", flat=True))
        generated = self.client.post(f"/api/availability-rules/{response.data['id']}/generate/")
        self.assertEqual(generated.status_code, 200)
        self.assertEqual(generated.data["created"], 0)
        self.assertEqual(list(AvailabilitySlot.objects.values_list("pk", flat=True)), slot_ids)

    def test_ninety_day_cap_weekday_clock_and_zone_validation(self):
        for overrides in ({"date_from": "2027-01-04", "date_to": "2027-04-04"}, {"weekdays": []}, {"weekdays": [7]}, {"end_time": "08:00"}, {"timezone": "Not/AZone"}):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.create(**overrides).status_code, 400)
        accepted = self.create(date_from="2027-01-04", date_to="2027-04-03")
        self.assertEqual(accepted.status_code, 201)

    def test_spring_nonexistent_local_time_skipped_with_warning(self):
        response = self.create(weekdays=[6], date_from="2027-03-28", date_to="2027-03-28", start_time="02:15", end_time="03:15")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["generation"]["created"], 0)
        self.assertIn("2027-03-28", response.data["generation"]["warnings"][0])

    def test_fall_ambiguous_time_uses_first_occurrence(self):
        response = self.create(weekdays=[6], date_from="2027-10-31", date_to="2027-10-31", start_time="02:15", end_time="02:45")
        self.assertEqual(response.status_code, 201)
        slot = AvailabilitySlot.objects.get(rule_id=response.data["id"])
        self.assertEqual(slot.starts_at, datetime(2027, 10, 31, 0, 15, tzinfo=dt_timezone.utc))
        self.assertEqual(slot.ends_at - slot.starts_at, timedelta(minutes=30))

    def test_edit_preserves_booked_occurrence_and_regenerates_only_free_future(self):
        rule, booked_slot, appointment = self.booked_rule()
        original_time = booked_slot.starts_at
        response = self.client.patch(f"/api/availability-rules/{rule.pk}/", {"start_time": "11:00", "end_time": "12:00"}, format="json")
        self.assertEqual(response.status_code, 200)
        booked_slot.refresh_from_db()
        appointment.refresh_from_db()
        self.assertEqual(booked_slot.starts_at, original_time)
        self.assertEqual(appointment.slot_id, booked_slot.pk)
        self.assertTrue(response.data["generation"]["warnings"])
        self.assertEqual(rule.slots.count(), 5)

    def test_exception_refuses_booked_date(self):
        rule, slot, appointment = self.booked_rule()
        response = self.client.post(f"/api/availability-rules/{rule.pk}/exceptions/", {"date": "2027-01-04", "reason": "Unavailable"}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertFalse(AvailabilityException.objects.exists())
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, "confirmed")

    def test_exception_idempotent_and_removal_restores_date(self):
        created = self.create()
        rule = AvailabilityRule.objects.get(pk=created.data["id"])
        url = f"/api/availability-rules/{rule.pk}/exceptions/"
        first = self.client.post(url, {"date": "2027-01-11", "reason": "Day off"}, format="json")
        second = self.client.post(url, {"date": "2027-01-11", "reason": "Updated"}, format="json")
        self.assertEqual((first.status_code, second.status_code), (201, 201))
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(rule.slots.count(), 3)
        self.assertEqual(self.client.delete(url+f"{first.data['id']}/").status_code, 204)
        self.assertEqual(rule.slots.count(), 4)

    def test_delete_keeps_booked_occurrence_and_manual_slot(self):
        rule, slot, appointment = self.booked_rule()
        manual = AvailabilitySlot.objects.create(expert=self.expert, starts_at=datetime(2027, 1, 5, 9, tzinfo=dt_timezone.utc), ends_at=datetime(2027, 1, 5, 10, tzinfo=dt_timezone.utc), note="Manual")
        self.assertEqual(self.client.delete(f"/api/availability-rules/{rule.pk}/").status_code, 204)
        slot.refresh_from_db()
        manual.refresh_from_db()
        self.assertIsNone(slot.rule_id)
        self.assertEqual(manual.note, "Manual")
        self.assertEqual(Appointment.objects.get(pk=appointment.pk).slot_id, slot.pk)
        self.assertEqual(AvailabilitySlot.objects.count(), 2)

    def test_other_expert_and_client_cannot_mutate_rules(self):
        response = self.create()
        other = get_user_model().objects.create_user(email="other.rule@test.test", role="humai")
        self.client.force_authenticate(other)
        url = f"/api/availability-rules/{response.data['id']}/"
        self.assertEqual(self.client.patch(url, {"is_active": False}, format="json").status_code, 404)
        self.assertEqual(self.client.post(url+"generate/").status_code, 404)
        self.assertEqual(self.create().status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_disabling_rule_keeps_manual_slots_unchanged(self):
        response = self.create()
        manual = AvailabilitySlot.objects.create(expert=self.expert, starts_at=datetime(2027, 1, 6, 9, tzinfo=dt_timezone.utc), ends_at=datetime(2027, 1, 6, 10, tzinfo=dt_timezone.utc))
        changed = self.client.patch(f"/api/availability-rules/{response.data['id']}/", {"is_active": False}, format="json")
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(list(AvailabilitySlot.objects.values_list("pk", flat=True)), [manual.pk])

    def test_existing_manual_exact_interval_is_not_adopted(self):
        manual = AvailabilitySlot.objects.create(expert=self.expert, starts_at=datetime(2027, 1, 4, 8, tzinfo=dt_timezone.utc), ends_at=datetime(2027, 1, 4, 9, tzinfo=dt_timezone.utc))
        response = self.create()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["generation"]["created"], 3)
        manual.refresh_from_db()
        self.assertIsNone(manual.rule_id)
        self.assertTrue(response.data["generation"]["warnings"])

    def test_explicit_block_survives_rule_patch_and_generation(self):
        response = self.create()
        rule = AvailabilityRule.objects.get(pk=response.data["id"])
        slot = rule.slots.order_by("starts_at").first()
        self.assertEqual(self.client.patch(f"/api/availability/{slot.pk}/", {"is_available": False}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(f"/api/availability-rules/{rule.pk}/", {"date_to": "2027-01-31"}, format="json").status_code, 200)
        self.assertEqual(self.client.post(f"/api/availability-rules/{rule.pk}/generate/").status_code, 200)
        slot.refresh_from_db()
        self.assertTrue(slot.manual_blocked)
        self.assertFalse(slot.is_available)

    def test_removing_exception_restores_cancelled_historical_slot(self):
        rule, slot, appointment = self.booked_rule()
        self.assertEqual(self.client.post(f"/api/appointments/{appointment.pk}/cancel/").status_code, 200)
        url = f"/api/availability-rules/{rule.pk}/exceptions/"
        response = self.client.post(url, {"date": "2027-01-04"}, format="json")
        self.assertEqual(response.status_code, 201)
        slot.refresh_from_db()
        self.assertFalse(slot.is_available)
        self.assertFalse(slot.manual_blocked)
        self.assertEqual(self.client.delete(url+f"{response.data['id']}/").status_code, 204)
        slot.refresh_from_db()
        self.assertTrue(slot.is_available)

    def test_removing_exception_never_clears_explicit_block_on_history(self):
        rule, slot, appointment = self.booked_rule()
        self.assertEqual(self.client.post(f"/api/appointments/{appointment.pk}/cancel/").status_code, 200)
        self.assertEqual(self.client.post(f"/api/availability/{slot.pk}/block/").status_code, 200)
        url = f"/api/availability-rules/{rule.pk}/exceptions/"
        response = self.client.post(url, {"date": "2027-01-04"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.delete(url+f"{response.data['id']}/").status_code, 204)
        slot.refresh_from_db()
        self.assertTrue(slot.manual_blocked)
        self.assertFalse(slot.is_available)
