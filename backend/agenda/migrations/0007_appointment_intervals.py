from django.db import migrations, models


def copy_slot_intervals(apps, schema_editor):
    Appointment = apps.get_model("agenda", "Appointment")
    for appointment in Appointment.objects.select_related("slot").all().iterator():
        appointment.starts_at = appointment.slot.starts_at
        appointment.ends_at = appointment.slot.ends_at
        appointment.save(update_fields=["starts_at", "ends_at"])


class Migration(migrations.Migration):
    dependencies = [("agenda", "0006_appointment_reminder_revision_notification")]
    operations = [
        migrations.AddField(model_name="appointment", name="starts_at", field=models.DateTimeField(null=True)),
        migrations.AddField(model_name="appointment", name="ends_at", field=models.DateTimeField(null=True)),
        migrations.RunPython(copy_slot_intervals, migrations.RunPython.noop),
        migrations.AlterField(model_name="appointment", name="starts_at", field=models.DateTimeField()),
        migrations.AlterField(model_name="appointment", name="ends_at", field=models.DateTimeField()),
        migrations.RemoveConstraint(model_name="appointment", name="one_confirmed_appointment_per_slot"),
        migrations.AddConstraint(model_name="appointment", constraint=models.CheckConstraint(condition=models.Q(ends_at__gt=models.F("starts_at")), name="appointment_end_after_start")),
    ]
