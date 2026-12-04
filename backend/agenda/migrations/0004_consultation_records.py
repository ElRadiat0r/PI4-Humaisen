from django.db import migrations, models
import django.db.models.deletion


def preserve_legacy_appointments(apps, schema_editor):
    Appointment = apps.get_model("agenda", "Appointment")
    Consultation = apps.get_model("agenda", "Consultation")
    for appointment in Appointment.objects.all().iterator():
        status = {"confirmed": "planned", "cancelled": "cancelled", "completed": "completed"}[appointment.status]
        Consultation.objects.get_or_create(appointment=appointment, defaults={"status": status})


class Migration(migrations.Migration):
    dependencies = [("agenda", "0003_appointment_one_confirmed_appointment_per_project")]
    operations = [
        migrations.RenameField(model_name="appointment", old_name="consultation_id", new_name="legacy_consultation_id"),
        migrations.AlterField(model_name="appointment", name="legacy_consultation_id", field=models.PositiveIntegerField(null=True, blank=True)),
        migrations.CreateModel(name="Consultation", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("status", models.CharField(choices=[("planned", "Planned"), ("in_progress", "In progress"), ("completed", "Completed"), ("cancelled", "Cancelled")], default="planned", max_length=20)),
            ("started_at", models.DateTimeField(null=True, blank=True)),
            ("completed_at", models.DateTimeField(null=True, blank=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("appointment", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="consultation", to="agenda.appointment")),
        ]),
        migrations.RunPython(preserve_legacy_appointments, migrations.RunPython.noop),
    ]
