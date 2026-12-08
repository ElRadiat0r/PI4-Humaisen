from .tests import AgendaFixture
from .models import AvailabilityRule, AvailabilityException
from django.contrib.auth import get_user_model
from datetime import time


class AgendaPrivacyTests(AgendaFixture):
    def setUp(self):
        super().setUp()
        self.slot.note = "Private note"
        self.slot.save()
        self.rule = AvailabilityRule.objects.create(expert=self.expert, weekdays=[0], start_time=time(9), end_time=time(10), date_from=self.start.date(), date_to=self.start.date(), timezone="UTC")
        AvailabilityException.objects.create(rule=self.rule, date=self.start.date(), reason="Private reason")

    def test_clients_see_slots_without_notes_and_no_rules_or_exceptions(self):
        client = get_user_model().objects.create_user(email="privacy.client@test.test", role="client")
        self.client.force_authenticate(client)
        self.assertNotIn("note", self.client.get(f"/api/availability/{self.slot.pk}/").data)
        self.assertEqual(self.client.get("/api/availability-rules/").data, [])
        self.assertEqual(self.client.get(f"/api/availability-rules/{self.rule.pk}/exceptions/").status_code, 404)

    def test_another_expert_cannot_read_private_rule_or_slot_note(self):
        other = get_user_model().objects.create_user(email="privacy.other@test.test", role="humai")
        self.client.force_authenticate(other)
        self.assertNotIn("note", self.client.get(f"/api/availability/{self.slot.pk}/").data)
        self.assertEqual(self.client.get(f"/api/availability-rules/{self.rule.pk}/").status_code, 404)

    def test_owner_and_admin_keep_private_details(self):
        for user in (self.expert.user, self.user):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(f"/api/availability/{self.slot.pk}/").data["note"], "Private note")
            self.assertEqual(self.client.get(f"/api/availability-rules/{self.rule.pk}/exceptions/").data[0]["reason"], "Private reason")
