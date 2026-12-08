
from django.db import models
from django.db.models import Q


class AvailabilitySlot(models.Model):
    rule = models.ForeignKey("AvailabilityRule", null=True, blank=True, on_delete=models.SET_NULL, related_name="slots")
    manual_blocked = models.BooleanField(default=False)
    expert = models.ForeignKey("experts.ExpertProfile", on_delete=models.PROTECT, related_name="%(class)s_records")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    is_available = models.BooleanField(default=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["starts_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=models.F("starts_at")),
                name="slot_end_after_start",
            ),
            models.UniqueConstraint(
                fields=["expert", "starts_at", "ends_at"],
                name="unique_expert_time_slot",
            ),
        ]

    def __str__(self):
        return f"Expert {self.expert_id}: {self.starts_at}"


class Appointment(models.Model):
    reminder_revision = models.PositiveIntegerField(default=0)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()


    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        CANCELLED = "cancelled", "Cancelled"
        COMPLETED = "completed", "Completed"

    project = models.ForeignKey("projects.Project", on_delete=models.PROTECT, related_name="appointments")
    expert = models.ForeignKey("experts.ExpertProfile", on_delete=models.PROTECT, related_name="%(class)s_records")
    legacy_consultation_id = models.PositiveIntegerField(null=True, blank=True)

    slot = models.ForeignKey(
        AvailabilitySlot,
        on_delete=models.PROTECT,
        related_name="appointments",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.CONFIRMED,
    )

    cancellation_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=models.F("starts_at")), name="appointment_end_after_start"),
            models.UniqueConstraint(fields=["project"], condition=Q(status="confirmed"), name="one_confirmed_appointment_per_project")
        ]

    def __str__(self):
        return f"Appointment {self.id} - {self.status}"


class Consultation(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    appointment = models.OneToOneField(Appointment, on_delete=models.PROTECT, related_name="consultation")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PLANNED)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AvailabilityRule(models.Model):
    expert = models.ForeignKey("experts.ExpertProfile", on_delete=models.PROTECT, related_name="availability_rules")
    weekdays = models.JSONField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    date_from = models.DateField()
    date_to = models.DateField()
    timezone = models.CharField(max_length=64)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(date_to__gte=models.F("date_from")), name="rule_date_order"),
            models.CheckConstraint(condition=models.Q(end_time__gt=models.F("start_time")), name="rule_clock_order"),
        ]


class AvailabilityException(models.Model):
    rule = models.ForeignKey(AvailabilityRule, on_delete=models.CASCADE, related_name="exceptions")
    date = models.DateField()
    reason = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["rule", "date"], name="unique_rule_exception_date")]


class Notification(models.Model):
    appointment = models.ForeignKey(Appointment, on_delete=models.PROTECT, related_name="notifications")
    recipient = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="notifications")
    lead_minutes = models.PositiveIntegerField(choices=[(1440, "24 hours"), (60, "1 hour")])
    revision = models.PositiveIntegerField(default=0)
    starts_at = models.DateTimeField()
    message = models.TextField()
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_valid = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["appointment", "recipient", "lead_minutes", "revision"], name="unique_recipient_appointment_reminder")]


class AgendaAuditEvent(models.Model):
    actor = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="agenda_audit_events")
    action = models.CharField(max_length=64)
    object_type = models.CharField(max_length=40)
    object_id = models.PositiveBigIntegerField()
    expert = models.ForeignKey("experts.ExpertProfile", on_delete=models.PROTECT, null=True, blank=True, related_name="agenda_audit_events")
    appointment = models.ForeignKey(Appointment, on_delete=models.PROTECT, null=True, blank=True, related_name="audit_events")
    created_at = models.DateTimeField(auto_now_add=True)
    metadata = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["expert", "created_at"]), models.Index(fields=["appointment", "created_at"])]
