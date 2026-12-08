from datetime import timedelta
from django.test import TransactionTestCase
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone


class AgendaLegacyMigrationTests(TransactionTestCase):
    """The integer IDs remain genuine profile/project IDs, without replacement rows."""
    def test_existing_rows_keep_ids_and_foreign_keys(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        before = [(app, name) for app, name in latest if app != "agenda"] + [("agenda", "0001_initial")]
        executor.migrate(before)
        apps = executor.loader.project_state(before).apps
        try:
            User = apps.get_model("accounts", "User")
            Expert = apps.get_model("experts", "ExpertProfile")
            Project = apps.get_model("projects", "Project")
            Slot = apps.get_model("agenda", "AvailabilitySlot")
            Appt = apps.get_model("agenda", "Appointment")
            user = User.objects.create(email="legacy@test.test", role="humai")
            expert = Expert.objects.create(user=user)
            project = Project.objects.create(owner=user, title="Legacy", description="Genuine legacy test record", status="SCHEDULED", assigned_expert=expert)
            start = timezone.now() + timedelta(days=2)
            slot = Slot.objects.create(expert_id=expert.pk, starts_at=start, ends_at=start+timedelta(hours=1))
            appt = Appt.objects.create(expert_id=expert.pk, project_id=project.pk, slot=slot, consultation_id=7)
            cancelled = Appt.objects.create(expert_id=expert.pk, project_id=project.pk, slot=slot, consultation_id=8, status="cancelled")
            completed = Appt.objects.create(expert_id=expert.pk, project_id=project.pk, slot=slot, consultation_id=9, status="completed")
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            new_apps = executor.loader.project_state(latest).apps
            migrated = new_apps.get_model("agenda", "Appointment").objects.get(pk=appt.pk)
            self.assertEqual((migrated.expert_id, migrated.project_id, migrated.slot_id), (expert.pk, project.pk, slot.pk))
            self.assertEqual(migrated.legacy_consultation_id, 7)
            self.assertEqual((migrated.starts_at, migrated.ends_at), (slot.starts_at, slot.ends_at))
            self.assertEqual(migrated.consultation.status, "planned")
            self.assertIsNone(migrated.consultation.started_at)
            for record, expected in ((cancelled, "cancelled"), (completed, "completed")):
                historical = new_apps.get_model("agenda", "Appointment").objects.get(pk=record.pk)
                self.assertEqual(historical.legacy_consultation_id, record.consultation_id)
                self.assertEqual(historical.consultation.status, expected)
                self.assertIsNone(historical.consultation.started_at)
                self.assertIsNone(historical.consultation.completed_at)
            self.assertEqual(new_apps.get_model("experts", "ExpertProfile").objects.count(), 1)
            self.assertEqual(new_apps.get_model("agenda", "AgendaAuditEvent").objects.count(), 0)
        finally:
            MigrationExecutor(connection).migrate(latest)
