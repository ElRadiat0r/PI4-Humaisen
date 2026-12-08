from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import close_old_connections, connections
from django.test import TransactionTestCase
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from rest_framework.test import APITestCase
from rest_framework import status

from .models import AvailabilitySlot, Appointment
from apps.experts.models import ExpertProfile, ExpertSkill, Skill
from apps.projects.models import Project


class AgendaFixture(APITestCase):

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            email="agenda@test.test", role="admin",
            password="TestPassword123!"
        )
        self.client.force_authenticate(user=self.user)

        expert_user = User.objects.create_user(email="expert@test.test", role="humai")
        self.expert = ExpertProfile.objects.create(user=expert_user, verification_status="VERIFIED")
        for name in ("Python", "Django", "SQL"):
            skill, _ = Skill.objects.get_or_create(name=name)
            ExpertSkill.objects.create(expert=self.expert, skill=skill)
        self.project = Project.objects.create(owner=self.user, title="Test", description="A sufficiently detailed project description", status="SUBMITTED", consent_data_processing=True)
        self.start = timezone.now() + timedelta(days=3)
        self.end = self.start + timedelta(hours=1)

        self.slot = AvailabilitySlot.objects.create(
            expert=self.expert,
            starts_at=self.start,
            ends_at=self.end,
            is_available=True,
        )

    def create_appointment(self, slot=None):
        return self.client.post(
            "/api/appointments/",
            {
                "project_id": self.project.pk,
                "expert_id": self.expert.pk,
                "consultation_id": 5,
                "slot": (slot or self.slot).id,
            },
            format="json",
        )

class AgendaAPITests(AgendaFixture):
    def test_list_availability(self):
        response = self.client.get("/api/availability/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_block_availability(self):
        response = self.client.post(
            f"/api/availability/{self.slot.id}/block/"
        )

        self.slot.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(self.slot.is_available)

    def test_create_appointment(self):
        response = self.create_appointment()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Appointment.objects.count(), 1)

    def test_prevent_double_booking(self):
        first_response = self.create_appointment()
        second_response = self.create_appointment()

        self.assertEqual(
            first_response.status_code,
            status.HTTP_201_CREATED
        )
        self.assertEqual(
            second_response.status_code,
            status.HTTP_409_CONFLICT
        )
        self.assertEqual(Appointment.objects.count(), 1)

    def test_cancel_appointment(self):
        response = self.create_appointment()
        appointment_id = response.data["id"]

        cancel_response = self.client.post(
            f"/api/appointments/{appointment_id}/cancel/",
            {"reason": "Test cancellation"},
            format="json",
        )

        self.assertEqual(
            cancel_response.status_code,
            status.HTTP_200_OK
        )

        appointment = Appointment.objects.get(id=appointment_id)
        self.assertEqual(
            appointment.status,
            Appointment.Status.CANCELLED
        )

    def test_reschedule_appointment(self):
        response = self.create_appointment()
        appointment_id = response.data["id"]

        new_slot = AvailabilitySlot.objects.create(
            expert=self.expert,
            starts_at=self.start + timedelta(days=1),
            ends_at=self.end + timedelta(days=1),
            is_available=True,
        )

        reschedule_response = self.client.post(
            f"/api/appointments/{appointment_id}/reschedule/",
            {"slot_id": new_slot.id},
            format="json",
        )

        self.assertEqual(
            reschedule_response.status_code,
            status.HTTP_200_OK
        )

        appointment = Appointment.objects.get(id=appointment_id)
        self.assertEqual(appointment.slot_id, new_slot.id)

    def test_matching_returns_available_expert(self):
        response = self.client.post(
            "/api/matching/",
            {
                "required_skills": ["Python", "Django"],
                "starts_at": self.start.isoformat(),
                "ends_at": self.end.isoformat(),
                "candidates": [
                    {
                        "expert_id": self.expert.pk,
                        "skills": ["Python", "Django", "SQL"],
                        "is_verified": True,
                        "experience_years": 5,
                    },
                    {
                        "expert_id": 2,
                        "skills": ["Python"],
                        "is_verified": True,
                        "experience_years": 3,
                    },
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(response.data["results"][0]["expert_id"], self.expert.pk)


class AgendaPermissionTests(AgendaFixture):
    def test_client_cannot_manage_expert_slots(self):
        user = get_user_model().objects.create_user(email="other@test.test", role="client")
        self.client.force_authenticate(user)
        response = self.client.post(f"/api/availability/{self.slot.pk}/block/")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.create_appointment().status_code, 403)

    def test_unrelated_user_cannot_read_appointment(self):
        created = self.create_appointment()
        user = get_user_model().objects.create_user(email="stranger@test.test", role="client")
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get(f"/api/appointments/{created.data['id']}/").status_code, 404)

    def test_invalid_project_id_is_rejected(self):
        response = self.client.post("/api/appointments/", {"project_id": 999999, "expert_id": self.expert.pk, "consultation_id": 5, "slot": self.slot.pk}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_expert_can_manage_only_own_slots_and_read_own_appointments(self):
        self.create_appointment()
        self.client.force_authenticate(self.expert.user)
        self.assertEqual(len(self.client.get("/api/appointments/").data), 1)
        user = get_user_model().objects.create_user(email="unrelated.expert@test.test", role="humai")
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get("/api/appointments/").data, [])
        self.assertEqual(self.client.patch(f"/api/availability/{self.slot.pk}/", {"note": "unauthorized"}, format="json").status_code, 403)

    def test_unauthenticated_access_is_rejected(self):
        self.client.force_authenticate(None)
        for url in ("/api/availability/", "/api/appointments/"):
            self.assertEqual(self.client.get(url).status_code, 401)


class AgendaTransactionTests(AgendaFixture):
    def test_booking_and_cancellation_update_project(self):
        response = self.create_appointment()
        self.project.refresh_from_db()
        self.assertEqual((self.project.status, self.project.assigned_expert_id), ("SCHEDULED", self.expert.pk))
        blocked = self.client.post(f"/api/projects/{self.project.pk}/cancel/")
        self.assertEqual(blocked.status_code, 400)
        self.client.post(f"/api/appointments/{response.data['id']}/cancel/")
        self.project.refresh_from_db()
        self.assertEqual((self.project.status, self.project.assigned_expert_id), ("SUBMITTED", None))

    def test_overlapping_different_slots_are_not_double_booked(self):
        self.assertEqual(self.create_appointment().status_code, 201)
        other = Project.objects.create(owner=self.user, title="Other", description="Another detailed project", status="SUBMITTED")
        overlap = AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.start + timedelta(minutes=15), ends_at=self.end + timedelta(minutes=15))
        response = self.client.post("/api/appointments/", {"project_id": other.pk, "expert_id": self.expert.pk, "slot": overlap.pk, "consultation_id": 9}, format="json")
        self.assertEqual(response.status_code, 409)

    def test_cancelled_appointment_cannot_be_rescheduled(self):
        created = self.create_appointment()
        url = f"/api/appointments/{created.data['id']}/"
        self.client.post(url + "cancel/")
        self.assertEqual(self.client.post(url + "reschedule/", {"slot_id": self.slot.pk}, format="json").status_code, 409)


class SlotMutationTests(AgendaFixture):
    def test_booked_slot_cannot_be_moved_blocked_or_deleted(self):
        self.create_appointment()
        url = f"/api/availability/{self.slot.pk}/"
        self.assertEqual(self.client.patch(url, {"is_available": False}, format="json").status_code, 409)
        self.assertEqual(self.client.patch(url, {"starts_at": (self.start + timedelta(minutes=5)).isoformat()}, format="json").status_code, 409)
        self.assertEqual(self.client.delete(url).status_code, 409)
        self.assertEqual(self.client.patch(url, {"note": "An allowed note"}, format="json").status_code, 200)

    def test_past_slot_is_rejected(self):
        response = self.client.post("/api/availability/", {"expert_id": self.expert.pk, "starts_at": (timezone.now() - timedelta(days=2)).isoformat(), "ends_at": (timezone.now() - timedelta(days=1)).isoformat()}, format="json")
        self.assertEqual(response.status_code, 400)


class MatchingValidationTests(AgendaFixture):
    def test_minimum_level_uses_database_level_and_validates_range(self):
        self.assertEqual(len(self.matching().data["results"]), 1)
        self.assertEqual(self.matching(min_level=2).data["results"], [])
        self.expert.level = 3
        self.expert.save()
        self.assertEqual(len(self.matching(min_level=3).data["results"]), 1)
        for value in (0, 4, "bad", None):
            self.assertEqual(self.matching(min_level=value).status_code, 400)

    def matching(self, **overrides):
        body = {"required_skills": ["Python"], "starts_at": self.start.isoformat(), "ends_at": self.end.isoformat()}
        body.update(overrides)
        return self.client.post("/api/matching/", body, format="json")

    def test_booked_expert_is_not_recommended(self):
        self.create_appointment()
        self.assertEqual(self.matching().data["results"], [])

    def test_matching_excludes_unbookable_wide_slot(self):
        self.create_appointment()
        AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.start, ends_at=self.end+timedelta(hours=3))
        result = self.matching(starts_at=(self.end+timedelta(hours=1)).isoformat(), ends_at=(self.end+timedelta(hours=2)).isoformat())
        self.assertEqual(result.data["results"], [])

    def test_matching_lists_only_bookable_slot_ids_for_an_expert(self):
        self.create_appointment()
        wide = AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.start, ends_at=self.end+timedelta(hours=3))
        narrow = AvailabilitySlot.objects.create(expert=self.expert, starts_at=self.end+timedelta(hours=1), ends_at=self.end+timedelta(hours=2))
        result = self.matching(starts_at=narrow.starts_at.isoformat(), ends_at=narrow.ends_at.isoformat())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["results"][0]["slot_ids"], [narrow.pk])
        self.assertNotIn(wide.pk, result.data["results"][0]["slot_ids"])

    def test_untrusted_candidate_metadata_is_ignored(self):
        result = self.matching(candidates=[{"expert_id": self.expert.pk, "skills": ["Invented"], "experience_years": 9999, "is_verified": False}])
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["results"][0]["score"], 90)
        self.expert.verification_status = "PENDING"
        self.expert.save()
        self.assertEqual(self.matching(candidates=[{"expert_id": self.expert.pk, "is_verified": True}]).data["results"], [])

    def test_invalid_matching_inputs_return_400(self):
        for kwargs in ({"starts_at": self.start.replace(tzinfo=None).isoformat()}, {"required_skills": [{}]}, {"ends_at": "invalid"}, {"ends_at": self.start.isoformat()}, {"candidates": [{"expert_id": "bad"}]}):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.matching(**kwargs).status_code, 400)

    def test_naive_slot_date_and_invalid_query_are_rejected(self):
        self.assertEqual(self.client.patch(f"/api/availability/{self.slot.pk}/", {"starts_at": self.start.replace(tzinfo=None).isoformat()}, format="json").status_code, 400)
        self.assertEqual(self.client.get("/api/availability/?expert_id=abc").status_code, 400)
        self.assertEqual(self.client.get("/api/appointments/?project_id=abc").status_code, 400)

    def test_matching_query_count_does_not_grow_per_expert(self):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        with CaptureQueriesContext(connection) as first:
            self.assertEqual(self.matching().status_code, 200)
        for i in range(5):
            user = get_user_model().objects.create_user(email=f"batch-{i}@test.test", role="humai")
            expert = ExpertProfile.objects.create(user=user, verification_status="VERIFIED")
            ExpertSkill.objects.create(expert=expert, skill=Skill.objects.get(name="Python"))
            AvailabilitySlot.objects.create(expert=expert, starts_at=self.start, ends_at=self.end)
        with CaptureQueriesContext(connection) as several:
            self.assertEqual(len(self.matching().data["results"]), 6)
        self.assertEqual(len(first), len(several))
        self.assertLessEqual(len(several), 3)

    def test_slot_expert_cannot_be_reassigned(self):
        other_user = get_user_model().objects.create_user(email="secondexpert@test.test", role="humai")
        other = ExpertProfile.objects.create(user=other_user)
        response = self.client.patch(f"/api/availability/{self.slot.pk}/", {"expert_id": other.pk}, format="json")
        self.assertEqual(response.status_code, 400)
