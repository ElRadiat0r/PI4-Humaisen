import uuid

from django.conf import settings
from django.db import models


class Project(models.Model):
    """Dossier Projet (version minimale)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="projects")
    problem_statement = models.TextField(blank=True)
    domain = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=30, default="open")
    # La forme réelle des « consentements » reste à fixer avec T3 ; seul ce booléen compte ici.
    recording_consent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class Appointment(models.Model):
    """Rendez-vous (version minimale)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="appointments")
    expert = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="expert_appointments")
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=30, default="confirmed")
    source = models.CharField(max_length=30, default="booking")


def artifact_upload_to(instance, filename):
    return f"projects/{instance.project_id}/{instance.owner_type}/{instance.owner_id}/{filename}"


class Artifact(models.Model):
    """Fichier versionné rattaché à un objet (ici : une consultation)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="artifacts")
    type = models.CharField(max_length=50)  # ex. audio_recording, transcript
    owner_type = models.CharField(max_length=50)  # ex. "consultation"
    owner_id = models.UUIDField()
    file = models.FileField(upload_to=artifact_upload_to, max_length=255)
    checksum = models.CharField(max_length=64)  # sha256 hexadécimal
    version = models.PositiveIntegerField(default=1)
    provenance = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["owner_type", "owner_id", "type"])]
        constraints = [
            # Deux versions (ou deux morceaux) de même numéro pour le même objet : impossible.
            models.UniqueConstraint(fields=["owner_type", "owner_id", "type", "version"], name="artifact_unique_version")
        ]


class AuditEvent(models.Model):
    """Journal des actions : qui a fait quoi, sur quel objet, quand."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=100)
    object_type = models.CharField(max_length=50)
    object_id = models.CharField(max_length=64)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


def record_audit(actor, action, obj, **data):
    """Ajoute une ligne au journal. `actor` peut être None (action système, ex. tâche de transcription)."""
    if actor is not None and not getattr(actor, "is_authenticated", False):
        actor = None
    return AuditEvent.objects.create(
        actor=actor,
        action=action,
        object_type=obj._meta.model_name,
        object_id=str(obj.pk),
        data=data,
    )
