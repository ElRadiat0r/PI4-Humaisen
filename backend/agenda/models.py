
from django.db import models
from django.db.models import Q


class AvailabilitySlot(models.Model):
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
            models.UniqueConstraint(
                fields=["slot"],
                condition=Q(status="confirmed"),
                name="one_confirmed_appointment_per_slot",
            ),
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
