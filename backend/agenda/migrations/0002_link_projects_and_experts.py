from django.db import migrations, models
import django.db.models.deletion


def verify_legacy_ids(apps, schema_editor):
    Slot = apps.get_model("agenda", "AvailabilitySlot")
    Appointment = apps.get_model("agenda", "Appointment")
    Expert = apps.get_model("experts", "ExpertProfile")
    Project = apps.get_model("projects", "Project")
    if Slot.objects.exclude(expert_id__in=Expert.objects.values("id")).exists() or Appointment.objects.exclude(expert_id__in=Expert.objects.values("id")).exists() or Appointment.objects.exclude(project_id__in=Project.objects.values("id")).exists():
        raise RuntimeError("Legacy agenda IDs have no matching P2 records. Back up the database and map these IDs to genuine projects/expert profiles before retrying; no records were fabricated or deleted.")
    for appt in Appointment.objects.select_related("slot"):
        if appt.expert_id != appt.slot.expert_id:
            raise RuntimeError("Legacy appointment/slot expert mismatch: reconcile before migration.")
        if appt.status == "confirmed":
            project = Project.objects.get(pk=appt.project_id)
            if project.status != "SCHEDULED" or project.assigned_expert_id != appt.expert_id:
                raise RuntimeError("Legacy confirmed appointments require their genuine project to be SCHEDULED and assigned to the same expert. Review and reconcile project state before migration.")


class Migration(migrations.Migration):
    dependencies = [("agenda", "0001_initial"), ("experts", "0001_initial"), ("projects", "0001_initial")]
    operations = [
        migrations.RunPython(verify_legacy_ids, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name="availabilityslot", name="unique_expert_time_slot"),
        migrations.RenameField(model_name="availabilityslot", old_name="expert_id", new_name="expert"),
        migrations.AlterField(model_name="availabilityslot", name="expert", field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="%(class)s_records", to="experts.expertprofile")),
        migrations.AddConstraint(model_name="availabilityslot", constraint=models.UniqueConstraint(fields=["expert", "starts_at", "ends_at"], name="unique_expert_time_slot")),
        migrations.RenameField(model_name="appointment", old_name="expert_id", new_name="expert"),
        migrations.AlterField(model_name="appointment", name="expert", field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="%(class)s_records", to="experts.expertprofile")),
        migrations.RenameField(model_name="appointment", old_name="project_id", new_name="project"),
        migrations.AlterField(model_name="appointment", name="project", field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="appointments", to="projects.project")),
    ]
