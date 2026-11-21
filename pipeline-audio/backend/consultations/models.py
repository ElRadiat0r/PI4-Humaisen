import uuid

from django.db import models
from django.utils import timezone

from .commun import APPOINTMENT_MODEL


class Status(models.TextChoices):
    SCHEDULED = "scheduled", "Prévue"
    IN_PROGRESS = "in_progress", "En cours"
    INTERRUPTED = "interrupted", "Interrompue"
    ENDED = "ended", "Terminée"
    CLOSED_NO_RECORDING = "closed_no_recording", "Close sans enregistrement"
    TRANSCRIBING = "transcribing", "Transcription en cours"
    TRANSCRIBED = "transcribed", "Transcrite"
    TRANSCRIPTION_FAILED = "transcription_failed", "Échec de transcription"


# Seules ces transitions sont permises. Toute autre lève InvalidTransition (HTTP 409 côté API).
ALLOWED_TRANSITIONS = {
    Status.SCHEDULED: {Status.IN_PROGRESS},
    Status.IN_PROGRESS: {Status.INTERRUPTED, Status.ENDED},
    Status.INTERRUPTED: {Status.IN_PROGRESS, Status.ENDED},
    Status.ENDED: {Status.TRANSCRIBING, Status.CLOSED_NO_RECORDING},
    # → closed_no_recording depuis les états suivants : consentement retiré, enregistrements effacés.
    Status.TRANSCRIBING: {Status.TRANSCRIBED, Status.TRANSCRIPTION_FAILED, Status.CLOSED_NO_RECORDING},
    Status.TRANSCRIPTION_FAILED: {Status.TRANSCRIBING, Status.CLOSED_NO_RECORDING},  # relance
    Status.TRANSCRIBED: {Status.TRANSCRIBING, Status.CLOSED_NO_RECORDING},  # nouvelle version
    Status.CLOSED_NO_RECORDING: set(),
}


class InvalidTransition(Exception):
    def __init__(self, current, target):
        super().__init__(f"Transition interdite : {current} → {target}")
        self.current = current
        self.target = target


class Consultation(models.Model):
    class Mode(models.TextChoices):
        AUDIO = "audio", "Audio"
        VIDEO = "video", "Vidéo"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appointment = models.OneToOneField(
        APPOINTMENT_MODEL, on_delete=models.PROTECT, related_name="consultation"
    )
    mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.AUDIO)
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.SCHEDULED)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    recording_allowed = models.BooleanField(default=False)  # copie du consentement au démarrage
    room_name = models.CharField(max_length=100, blank=True)
    transcript_version = models.PositiveIntegerField(default=0)  # 0 = pas encore de transcript
    last_error = models.TextField(blank=True)
    # Suivi de la transcription en cours : essais de la série (remis à 0 à chaque demande) et heure de la dernière
    # mise en file ou du dernier essai commencé. Sert à borner les rejeux (worker tué) et à repérer les bloquées.
    transcription_attempts = models.PositiveIntegerField(default=0)
    transcription_queued_at = models.DateTimeField(null=True, blank=True)
    # Heure du dernier changement d'état : repère les appels abandonnés (coupure jamais reprise ni terminée).
    status_changed_at = models.DateTimeField(null=True, blank=True)
    # Consentement retiré pendant l'appel mais LiveKit injoignable : l'arrêt de l'enregistrement est à refaire
    # (synchroniser_livekit, et /join/ refuse tant que ce n'est pas fait).
    livekit_stop_pending = models.BooleanField(default=False)
    # Salle LiveKit ouverte pour cet appel : enregistre-t-elle (None = pas de salle connue) et son identifiant
    # (« RM_… », pour reconnaître une notification qui concerne une salle déjà remplacée).
    room_recording = models.BooleanField(null=True, blank=True)
    room_sid = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Consultation {self.id} ({self.status})"

    @property
    def project(self):
        return self.appointment.project

    def can_transition_to(self, target) -> bool:
        return target in ALLOWED_TRANSITIONS[Status(self.status)]

    def transition_to(self, target):
        if not self.can_transition_to(target):
            raise InvalidTransition(self.status, target)
        self.status = target
        self.status_changed_at = timezone.now()


class LiveKitEgress(models.Model):
    """Un enregistrement LiveKit en cours ou fini : une piste audio d'un participant (« track egress »).

    Sert à savoir si des fichiers sont encore attendus avant de transcrire, et à ne ranger chaque fichier qu'une fois.
    """

    FINAL_STATUSES = {"EGRESS_COMPLETE", "EGRESS_FAILED", "EGRESS_ABORTED", "EGRESS_LIMIT_REACHED"}
    # Fichier complet et lisible : fini normalement, ou arrêté par la limite de durée de LiveKit (audio jusque-là).
    INGESTIBLE_STATUSES = {"EGRESS_COMPLETE", "EGRESS_LIMIT_REACHED"}

    egress_id = models.CharField(max_length=100, primary_key=True)
    consultation = models.ForeignKey(Consultation, on_delete=models.CASCADE, related_name="egresses")
    status = models.CharField(max_length=30)  # nom LiveKit : EGRESS_ACTIVE, EGRESS_COMPLETE...
    participant_identity = models.CharField(max_length=100, blank=True)  # ex. « client-12 »
    track_id = models.CharField(max_length=100, blank=True)
    location = models.CharField(max_length=500, blank=True)  # chemin du fichier vu par le conteneur egress
    media_started_at = models.DateTimeField(null=True, blank=True)  # premier échantillon audio du fichier
    error = models.TextField(blank=True)
    # « » = pas encore rangé ; « ingested » = rangé comme morceau ; « skipped » = rien à ranger (échec, refus...)
    ingest_state = models.CharField(max_length=20, blank=True)
    recording_part = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def is_final(self) -> bool:
        return self.status in self.FINAL_STATUSES


class LiveKitWebhookEvent(models.Model):
    """Identifiants des notifications LiveKit déjà traitées : une notification reçue deux fois n'agit qu'une fois."""

    event_id = models.CharField(max_length=100, primary_key=True)
    event = models.CharField(max_length=50)
    room_name = models.CharField(max_length=100, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
