"""Transcription en tâche de fond.

Deux modes (réglage TRANSCRIPTION_MODE) :
- "sync"   : la transcription s'exécute juste après le commit, dans le même processus (dev, démo sans Redis) ;
             pas de relance automatique : en cas d'échec, POST /transcribe/ relance à la main.
- "celery" : un worker Celery la prend en charge, avec TRANSCRIPTION_MAX_RETRIES relances espacées
             (délai doublé à chaque fois) avant de passer la consultation en « transcription_failed ».

Garde-fous :
- une erreur définitive (fichier illisible, moteur absent) échoue tout de suite, sans relance ;
- chaque essai est compté en base : un worker tué en pleine transcription (rejoué par Celery grâce à acks_late)
  ne peut pas boucler indéfiniment ;
- si la file de tâches est injoignable au moment de la mise en file, la consultation passe en échec
  (relance possible) au lieu de rester bloquée en « transcribing » ;
- `python manage.py relancer_transcriptions` reprend celles qui seraient restées bloquées malgré tout.
"""

import logging
import time
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

from . import services
from .commun import record_audit
from .models import Consultation, Status
from .stt import PermanentTranscriptionError, get_provider
from .transcript import build_transcript_document

logger = logging.getLogger(__name__)


def max_attempts() -> int:
    return settings.TRANSCRIPTION_MAX_RETRIES + 1


def enqueue_transcription(consultation_id):
    mode = settings.TRANSCRIPTION_MODE
    if mode == "sync":
        transaction.on_commit(lambda: run_transcription(consultation_id))
    elif mode == "celery":
        transaction.on_commit(lambda: _send_to_celery(consultation_id))
    else:
        raise ImproperlyConfigured(f"TRANSCRIPTION_MODE inconnu : {mode!r}")


def _send_to_celery(consultation_id):
    try:
        transcribe_consultation.delay(str(consultation_id))
    except Exception as exc:  # Redis arrêté, réseau...
        logger.exception("Mise en file impossible pour %s", consultation_id)
        fail_transcription(consultation_id, f"File de tâches injoignable : {exc}")


@shared_task(
    bind=True,
    name="consultations.transcribe_consultation",
    soft_time_limit=settings.TRANSCRIPTION_TIME_LIMIT_S,
    time_limit=settings.TRANSCRIPTION_TIME_LIMIT_S + 60,
)
def transcribe_consultation(self, consultation_id):
    """Tâche Celery : transcrit, et relance plus tard en cas d'erreur passagère tant qu'il reste des essais."""
    max_retries = settings.TRANSCRIPTION_MAX_RETRIES
    last_attempt = self.request.retries >= max_retries
    try:
        run_transcription(consultation_id, mark_failed=last_attempt)
    except Exception as exc:
        delay = settings.TRANSCRIPTION_RETRY_DELAY_S * 2**self.request.retries
        logger.warning("Transcription %s : essai %s raté, relance dans %ss", consultation_id,
                       self.request.retries + 1, delay)
        raise self.retry(exc=exc, countdown=delay, max_retries=max_retries)


def run_transcription(consultation_id, *, mark_failed=True):
    """Transcrit tous les morceaux d'enregistrement et stocke une nouvelle version du transcript.

    Idempotente : ne fait rien si la consultation n'est plus à l'état « transcribing ».
    En cas d'erreur passagère : passe en « transcription_failed » si mark_failed, sinon relève l'exception
    (pour que Celery relance) en laissant l'état « transcribing ». Erreur définitive : échec immédiat.
    """
    with transaction.atomic():
        c = services.locked(consultation_id)
        if c.status != Status.TRANSCRIBING:
            logger.info("Transcription ignorée pour %s (état %s)", c.id, c.status)
            return
        if services.enforce_consent(c, None):  # consentement retiré depuis la demande : tout est effacé
            return
        c.transcription_attempts += 1
        c.transcription_queued_at = timezone.now()  # dernier signe de vie : repère les tâches vraiment bloquées
        c.save(update_fields=["transcription_attempts", "transcription_queued_at", "updated_at"])
        attempts = c.transcription_attempts
        recordings = list(services.recordings_of(c))
    if attempts > max_attempts():
        fail_transcription(c.id, f"Abandon après {attempts - 1} essais (le worker s'est peut-être arrêté en route)")
        return

    began = time.monotonic()
    try:
        provider = get_provider()
        parts = []
        for recording in recordings:
            with services.local_path(recording) as path:
                try:
                    result = provider.transcribe(path, language=settings.STT_LANGUAGE)
                except PermanentTranscriptionError as exc:  # dire quel morceau pose problème
                    raise PermanentTranscriptionError(f"Morceau {recording.version} : {exc}") from exc
                parts.append((recording, result))
        document = build_transcript_document(c, c.transcript_version + 1, parts, timezone.now())
    except PermanentTranscriptionError as exc:
        logger.exception("Échec définitif de transcription pour %s", consultation_id)
        fail_transcription(c.id, str(exc))
        return
    except Exception as exc:
        if not mark_failed:
            raise
        logger.exception("Échec de transcription pour %s", consultation_id)
        fail_transcription(c.id, str(exc))
        return

    elapsed = round(time.monotonic() - began, 2)
    try:
        with transaction.atomic():
            c = services.locked(c)
            if c.status != Status.TRANSCRIBING:  # une autre exécution est passée avant
                return
            if services.enforce_consent(c, None):  # consentement retiré pendant la transcription
                return
            document["version"] = c.transcript_version + 1  # relu sous verrou : jamais deux fois le même numéro
            services.save_transcript(c, document)
            c.transcript_version = document["version"]
            c.last_error = ""
            c.transition_to(Status.TRANSCRIBED)
            c.save()
            audio = document["duration_s"]
            record_audit(None, "consultation.transcribed", c, version=c.transcript_version, elapsed_s=elapsed,
                         stt_provider=document["stt_provider"], audio_duration_s=audio, attempts=attempts,
                         realtime_factor=round(elapsed / audio, 3) if audio else None)
    except Exception as exc:  # stockage indisponible... : pas de consultation laissée « en cours » sans raison
        if not mark_failed:
            raise
        logger.exception("Enregistrement du transcript impossible pour %s", consultation_id)
        fail_transcription(consultation_id, f"Enregistrement du transcript impossible : {exc}")
        return
    logger.info("Consultation %s transcrite (v%s) en %ss", c.id, c.transcript_version, elapsed)


def fail_transcription(consultation_id, error):
    """Passe la consultation en « transcription_failed » (relance possible par POST /transcribe/)."""
    with transaction.atomic():
        c = services.locked(consultation_id)
        if c.status == Status.TRANSCRIBING:
            c.transition_to(Status.TRANSCRIPTION_FAILED)
            c.last_error = str(error)[:2000]
            c.save()
            record_audit(None, "consultation.transcription_failed", c, error=c.last_error,
                         attempts=c.transcription_attempts)


def requeue_stuck(older_than_s: int, *, dry_run=False) -> list[tuple[str, str]]:
    """Consultations en « transcribing » sans mise en file ni essai commencé depuis older_than_s secondes (worker
    perdu, tâche oubliée) : remises en file, ou passées en échec si elles ont épuisé leurs essais. Renvoie (id, action)."""
    limit = timezone.now() - timedelta(seconds=older_than_s)
    done = []
    for c in Consultation.objects.filter(status=Status.TRANSCRIBING, transcription_queued_at__lt=limit):
        action = "failed" if c.transcription_attempts >= max_attempts() else "requeued"
        done.append((str(c.id), action))
        if dry_run:
            continue
        if action == "failed":
            fail_transcription(c.id, f"Bloquée en transcription depuis plus de {older_than_s} s, essais épuisés")
            continue
        with transaction.atomic():
            current = services.locked(c)
            if current.status != Status.TRANSCRIBING:
                continue
            current.transcription_queued_at = timezone.now()
            current.save(update_fields=["transcription_queued_at", "updated_at"])
            record_audit(None, "consultation.transcription_requeued", current,
                         attempts=current.transcription_attempts)
            enqueue_transcription(current.id)
    return done
