"""Règles métier de la consultation. Les vues HTTP (et le webhook LiveKit) ne font qu'appeler ces fonctions."""

import hashlib
import json
import logging
import os
import tempfile
from contextlib import contextmanager
from datetime import timedelta

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .commun import Artifact, project_allows_recording, record_audit
from .models import Consultation, Status

logger = logging.getLogger(__name__)

RECORDING = "audio_recording"
TRANSCRIPT = "transcript"
OWNER_TYPE = "consultation"

# États où l'on peut encore déposer un morceau d'enregistrement.
UPLOAD_STATES = {Status.IN_PROGRESS, Status.INTERRUPTED, Status.ENDED}
# États depuis lesquels on peut (re)lancer une transcription.
TRANSCRIBE_STATES = {Status.ENDED, Status.TRANSCRIPTION_FAILED, Status.TRANSCRIBED}
# États « après l'appel » qu'un retrait de consentement fait passer en closed_no_recording.
AFTER_CALL_STATES = {Status.ENDED, Status.TRANSCRIBING, Status.TRANSCRIBED, Status.TRANSCRIPTION_FAILED}

# Signatures des conteneurs audio acceptés (on ne se fie pas à l'extension seule).
AUDIO_SIGNATURES = (
    lambda h: h[:4] == b"RIFF" and h[8:12] == b"WAVE",  # wav
    lambda h: h[:3] == b"ID3" or (len(h) > 1 and h[0] == 0xFF and h[1] & 0xE0 == 0xE0),  # mp3
    lambda h: h[:4] == b"OggS",  # ogg, oga, opus
    lambda h: h[:4] == b"fLaC",  # flac
    lambda h: h[:4] == b"\x1aE\xdf\xa3",  # webm / matroska
    lambda h: h[4:8] == b"ftyp",  # mp4, m4a
)


AUDIO_CONTENT_TYPES = {
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".ogg": "audio/ogg",
    ".oga": "audio/ogg", ".opus": "audio/ogg", ".webm": "audio/webm", ".flac": "audio/flac",
}


def audio_content_type(filename) -> str:
    return AUDIO_CONTENT_TYPES.get(os.path.splitext(filename)[1].lower(), "application/octet-stream")


class RecordingNotAllowed(Exception):
    """Pas (ou plus) de consentement à l'enregistrement pour cette consultation."""


class NotAllowedInState(Exception):
    """Action impossible dans l'état actuel de la consultation."""


class InvalidRecording(Exception):
    """Fichier audio refusé (format, taille, contenu)."""


def locked(consultation) -> Consultation:
    """Relit la consultation en la verrouillant jusqu'à la fin de la transaction (PostgreSQL ; SQLite sérialise)."""
    pk = consultation.pk if isinstance(consultation, Consultation) else consultation
    return Consultation.objects.select_for_update().select_related("appointment").get(pk=pk)


def recordings_of(consultation):
    return Artifact.objects.filter(owner_type=OWNER_TYPE, owner_id=consultation.id, type=RECORDING).order_by(
        "version", "created_at"
    )


def transcripts_of(consultation):
    return Artifact.objects.filter(owner_type=OWNER_TYPE, owner_id=consultation.id, type=TRANSCRIPT).order_by(
        "-version"
    )


# --- Cycle de l'appel -------------------------------------------------------------------------------------------


def create_consultation(appointment, actor) -> tuple[Consultation, bool]:
    """Crée la consultation du rendez-vous, ou renvoie celle qui existe déjà (idempotent)."""
    with transaction.atomic():
        consultation, created = Consultation.objects.get_or_create(appointment=appointment)
        if created:
            record_audit(actor, "consultation.created", consultation)
    return consultation, created


def start_consultation(consultation, actor) -> Consultation:
    """Démarre l'appel, ou le reprend après une coupure. Le consentement est relu à chaque (re)démarrage :
    s'il a été retiré entre-temps, les morceaux déjà enregistrés sont effacés."""
    with transaction.atomic():
        c = locked(consultation)
        c.transition_to(Status.IN_PROGRESS)
        enforce_consent(c, actor)
        c.started_at = c.started_at or timezone.now()
        c.recording_allowed = project_allows_recording(c.project)
        c.room_name = c.room_name or f"consultation-{c.id}"
        c.save()
        record_audit(actor, "consultation.started", c, recording_allowed=c.recording_allowed)
    from . import livekit

    # Consentement donné pendant la coupure : la salle existante n'enregistre pas, elle est remplacée (ensure_room).
    livekit.on_call_started(c)
    return c


def join_info(consultation, user, role) -> dict:
    """Ce qu'il faut au navigateur pour entrer dans la salle. Seulement pendant l'appel ; peut être redemandé
    autant de fois que nécessaire (deuxième participant, page rechargée, reconnexion)."""
    if consultation.status != Status.IN_PROGRESS:
        raise NotAllowedInState(f"L'appel n'est pas en cours (état {consultation.status})")
    from . import livekit

    return livekit.join_info(consultation, user, role)


def interrupt_consultation(consultation, actor, reason="manual") -> Consultation:
    """Coupure : l'appel est suspendu, les morceaux déjà reçus sont conservés. Reprise par start_consultation."""
    with transaction.atomic():
        c = locked(consultation)
        c.transition_to(Status.INTERRUPTED)
        c.save()
        record_audit(actor, "consultation.interrupted", c, reason=reason)
    return c


def end_consultation(consultation, actor, reason="manual", *, unchanged_before=None) -> Consultation:
    """Termine l'appel. Sans consentement : clôture sans enregistrement. Sinon : transcription dès que l'audio
    est là (tout de suite s'il est déjà reçu, sinon à l'arrivée du dernier enregistrement).

    `unchanged_before` (fin automatique) : ne fait rien si l'appel a changé d'état depuis cette heure (repris entre
    la recherche et le verrou)."""
    from . import livekit

    # 1. L'appel est terminé en base d'abord : la notification « salle fermée » qui suivra ne sera pas prise
    #    pour une coupure.
    with transaction.atomic():
        c = locked(consultation)
        if unchanged_before is not None and not _abandoned(c, unchanged_before):
            return c
        c.transition_to(Status.ENDED)
        c.ended_at = timezone.now()
        enforce_consent(c, actor)  # consentement retiré pendant l'appel : on efface et on clôt
        if c.status == Status.ENDED and not c.recording_allowed:
            c.transition_to(Status.CLOSED_NO_RECORDING)
        c.save()
        record_audit(actor, "consultation.ended", c, status=c.status, reason=reason)
    # 2. Fermer la salle : déconnecte tout le monde, termine et recense les enregistrements par participant.
    livekit.close_room(c)
    # 3. Transcrire tout de suite si l'audio est là et que plus rien n'est attendu (sinon : à l'arrivée du dernier).
    return maybe_start_transcription(c, actor)


CALL_STATES = {Status.IN_PROGRESS, Status.INTERRUPTED}


def _abandoned(c, limit) -> bool:
    return c.status in CALL_STATES and (c.status_changed_at or c.updated_at) < limit


def end_abandoned_calls(*, dry_run=False) -> list[tuple[str, str]]:
    """Termine les appels laissés ouverts : coupure jamais reprise ni terminée (participants partis en fermant
    l'onglet), ou appel « en cours » depuis plus que la durée maximale. Sans cela, ils ne seraient jamais transcrits
    ni purgés. L'audio déjà reçu est transcrit normalement. Renvoie (id, raison)."""
    now = timezone.now()
    rules = [
        (Status.INTERRUPTED, settings.CALL_INTERRUPTED_TIMEOUT_S, "abandoned_after_interruption"),
        (Status.IN_PROGRESS, settings.CALL_MAX_DURATION_S, "max_duration"),
    ]
    done = []
    for state, seconds, reason in rules:
        limit = now - timedelta(seconds=seconds)
        stale = Q(status_changed_at__lt=limit) | Q(status_changed_at__isnull=True, updated_at__lt=limit)
        for pk in Consultation.objects.filter(stale, status=state).values_list("pk", flat=True):
            done.append((str(pk), reason))
            if not dry_run:
                end_consultation(pk, None, reason=reason, unchanged_before=limit)
    return done


def transcription_can_start(c) -> bool:
    """Faux tant que des enregistrements LiveKit de l'appel sont encore en cours d'écriture."""
    from . import livekit

    return not livekit.recordings_pending(c)


def maybe_start_transcription(consultation, actor=None) -> Consultation:
    """Appelé quand un enregistrement arrive après la fin de l'appel (webhook, réconciliation) :
    lance la transcription si l'appel est fini et que plus rien n'est attendu."""
    with transaction.atomic():
        c = locked(consultation)
        if c.status == Status.ENDED and c.recording_allowed and transcription_can_start(c):
            if recordings_of(c).exists():
                _enter_transcribing(c)
                c.save()
                record_audit(actor, "consultation.transcription_requested", c, reason="recordings_complete")
                _enqueue(c)
            elif c.egresses.exists() and not c.last_error:
                # Appel LiveKit fini sans aucune piste utilisable (toutes en échec ou perdues) : on le dit au lieu
                # d'attendre en silence. Le dépôt manuel d'un fichier reste possible (secours).
                c.last_error = "Aucun enregistrement de l'appel n'a pu être récupéré : déposez le fichier audio."
                c.save(update_fields=["last_error", "updated_at"])
                record_audit(actor, "consultation.no_audio", c, egresses=c.egresses.count())
    return c


# --- Enregistrements --------------------------------------------------------------------------------------------


def add_recording(consultation, uploaded_file, actor, *, source="upload", speaker="unknown", started_at=None,
                  extra_provenance=None, auto_transcribe=True) -> Artifact:
    """Range un morceau d'enregistrement. Après la fin de l'appel, lance la transcription si plus rien n'est attendu.

    Le fichier est lu par blocs (jamais entièrement en mémoire). `speaker` et `started_at` (heure réelle de début
    du morceau) servent à remettre les pistes dans l'ordre chronologique quand chaque participant a son fichier.
    """
    _check_audio_file(uploaded_file)
    refused = False
    with transaction.atomic():
        c = locked(consultation)
        if enforce_consent(c, actor) or not c.recording_allowed:
            refused = True
        elif c.status not in UPLOAD_STATES:
            raise NotAllowedInState(f"Dépôt d'enregistrement impossible à l'état {c.status}")
        elif source == "upload" and recordings_of(c).count() >= settings.RECORDING_MAX_PARTS:
            raise InvalidRecording(f"Nombre maximal de morceaux atteint ({settings.RECORDING_MAX_PARTS})")
        else:
            artifact = _store_recording(c, uploaded_file, actor, source, speaker, started_at, extra_provenance)
            if auto_transcribe and c.status == Status.ENDED and transcription_can_start(c):
                _enter_transcribing(c)
                c.save()
                _enqueue(c)
    if refused:  # levé après le commit : l'effacement dû au retrait du consentement est conservé
        raise RecordingNotAllowed()
    return artifact


def _store_recording(c, uploaded_file, actor, source, speaker, started_at, extra_provenance):
    digest = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        digest.update(chunk)
    uploaded_file.seek(0)

    part = (recordings_of(c).order_by("-version").values_list("version", flat=True).first() or 0) + 1
    ext = os.path.splitext(uploaded_file.name)[1].lower()
    artifact = Artifact(
        project_id=c.appointment.project_id,
        type=RECORDING,
        owner_type=OWNER_TYPE,
        owner_id=c.id,
        checksum=digest.hexdigest(),
        version=part,  # pour un enregistrement, la « version » est le numéro du morceau
        provenance={
            "part": part,
            "source": source,
            "speaker": speaker,
            "started_at": started_at.isoformat() if started_at else None,
            "original_name": os.path.basename(uploaded_file.name),
            "content_type": audio_content_type(uploaded_file.name),  # pas celui déclaré par l'envoyeur
            "size_bytes": uploaded_file.size,
            **(extra_provenance or {}),
        },
        created_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    artifact.file.save(f"recording-part{part:02d}{ext}", uploaded_file, save=False)
    try:
        artifact.save()
    except Exception:
        artifact.file.storage.delete(artifact.file.name)  # pas de fichier orphelin si la ligne n'est pas écrite
        raise
    record_audit(actor, "consultation.recording_added", c, part=part, checksum=artifact.checksum, source=source,
                 speaker=speaker)
    return artifact


def _check_audio_file(uploaded_file):
    ext = os.path.splitext(uploaded_file.name or "")[1].lower()
    if ext not in settings.RECORDING_EXTENSIONS:
        raise InvalidRecording(f"Extension non acceptée : {ext or '(aucune)'}")
    if uploaded_file.size > settings.RECORDING_MAX_BYTES:
        raise InvalidRecording("Fichier trop volumineux")
    if uploaded_file.size == 0:
        raise InvalidRecording("Fichier vide")
    uploaded_file.seek(0)
    head = uploaded_file.read(16)
    uploaded_file.seek(0)
    if not any(sig(head) for sig in AUDIO_SIGNATURES):
        raise InvalidRecording("Le contenu n'est pas un fichier audio reconnu")


@contextmanager
def local_path(artifact):
    """Chemin local du fichier, même si le stockage est distant (S3) : on copie alors dans un fichier temporaire
    (fermé avant usage pour qu'un autre programme puisse l'ouvrir, y compris sous Windows)."""
    try:
        path = artifact.file.storage.path(artifact.file.name)
    except NotImplementedError:
        path = None
    if path is not None:
        yield path
        return
    suffix = os.path.splitext(artifact.file.name)[1]
    fd, tmp_name = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as tmp, artifact.file.open("rb") as src:
            for chunk in src.chunks():
                tmp.write(chunk)
        yield tmp_name
    finally:
        os.remove(tmp_name)


# --- Consentement -----------------------------------------------------------------------------------------------


def enforce_consent(c, actor) -> bool:
    """À appeler sous verrou. Si le dossier n'autorise plus l'enregistrement alors que cette consultation en a
    (ou en avait le droit) : efface enregistrements et transcripts, coupe l'enregistrement et, après l'appel,
    passe la consultation en closed_no_recording. Sauvegarde la consultation. Renvoie True si quelque chose a changé.
    """
    if project_allows_recording(c.project):
        return False
    artifacts = list(recordings_of(c)) + list(transcripts_of(c))
    if not (c.recording_allowed or artifacts):
        return False

    delete_artifacts(artifacts)

    if c.room_name:
        from . import livekit

        pk, room_name, in_call = c.pk, c.room_name, c.status in {Status.IN_PROGRESS, Status.INTERRUPTED}

        def stop_livekit():
            # Arrêter les enregistrements et la salle qui les déclenche ; LiveKit injoignable : à refaire.
            if in_call and not livekit.stop_recordings(room_name):
                Consultation.objects.filter(pk=pk).update(livekit_stop_pending=True)
            livekit.remove_leftover_files(room_name)  # pistes écrites mais pas (encore) rangées

        transaction.on_commit(stop_livekit)
    c.recording_allowed = False
    c.transcript_version = 0
    if c.status in AFTER_CALL_STATES:
        c.transition_to(Status.CLOSED_NO_RECORDING)
    c.save()
    record_audit(actor, "consultation.recordings_purged", c, reason="consent_withdrawn",
                 recordings=sum(a.type == RECORDING for a in artifacts),
                 transcripts=sum(a.type == TRANSCRIPT for a in artifacts))
    return True


def delete_artifacts(artifacts):
    """Supprime les lignes, puis les fichiers une fois l'effacement des lignes validé (jamais de ligne sans fichier).
    Un fichier impossible à effacer (ouvert ailleurs, stockage indisponible) est signalé sans bloquer les autres."""
    files = [(a.file.storage, a.file.name) for a in artifacts]
    Artifact.objects.filter(pk__in=[a.pk for a in artifacts]).delete()

    def remove():
        for storage, name in files:
            try:
                storage.delete(name)
            except Exception:
                logger.error("Fichier %s non effacé : à supprimer à la main", name, exc_info=True)

    transaction.on_commit(remove)


def on_consent_withdrawn(project, actor=None) -> int:
    """Efface enregistrements et transcripts de toutes les consultations du dossier dont le consentement est retiré.
    Appelée automatiquement à chaque enregistrement d'un dossier sans consentement (signals.py) ; T3 peut aussi
    l'appeler directement. Une consultation en erreur n'empêche pas de traiter les suivantes. Renvoie le nombre touché.
    """
    ids = list(Consultation.objects.filter(appointment__project=project).values_list("pk", flat=True))
    with_data = Artifact.objects.filter(owner_type=OWNER_TYPE, owner_id__in=ids, type__in=[RECORDING, TRANSCRIPT])
    candidates = Consultation.objects.filter(
        Q(recording_allowed=True) | Q(pk__in=with_data.values("owner_id")), pk__in=ids
    ).values_list("pk", flat=True)
    touched = 0
    for pk in list(candidates):
        try:
            with transaction.atomic():
                if enforce_consent(locked(pk), actor):
                    touched += 1
        except Exception:
            logger.exception("Retrait du consentement : consultation %s non traitée", pk)
    return touched


def refresh_consent(consultation, actor) -> bool:
    """Relit le consentement avant de servir la consultation : s'il a été retiré sans que le module soit prévenu,
    l'effacement a lieu maintenant (rien n'est servi). Renvoie True si quelque chose a été effacé."""
    if project_allows_recording(consultation.project):
        return False
    with transaction.atomic():
        return enforce_consent(locked(consultation), actor)


# --- Transcription ----------------------------------------------------------------------------------------------


def request_transcription(consultation, actor) -> Consultation:
    """(Re)lance la transcription : après un échec, ou pour produire une nouvelle version."""
    refused = False
    with transaction.atomic():
        c = locked(consultation)
        if enforce_consent(c, actor) or not project_allows_recording(c.project):
            refused = True
        else:
            if c.status not in TRANSCRIBE_STATES:
                raise NotAllowedInState(f"Transcription impossible à l'état {c.status}")
            if not recordings_of(c).exists():
                raise NotAllowedInState("Aucun enregistrement à transcrire")
            if not transcription_can_start(c):
                raise NotAllowedInState("Des enregistrements de l'appel ne sont pas encore arrivés")
            _enter_transcribing(c)
            c.save()
            record_audit(actor, "consultation.transcription_requested", c)
            _enqueue(c)
    if refused:
        raise RecordingNotAllowed()
    return c


def _enter_transcribing(c):
    c.transition_to(Status.TRANSCRIBING)
    c.last_error = ""
    c.transcription_attempts = 0
    c.transcription_queued_at = timezone.now()


def _enqueue(c):
    from .tasks import enqueue_transcription

    enqueue_transcription(c.id)


def save_transcript(c, document: dict) -> Artifact:
    content = json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8")
    artifact = Artifact(
        project_id=c.appointment.project_id,
        type=TRANSCRIPT,
        owner_type=OWNER_TYPE,
        owner_id=c.id,
        checksum=hashlib.sha256(content).hexdigest(),
        version=document["version"],
        provenance={
            "stt_provider": document["stt_provider"],
            "stt_model": document["stt_model"],
            "recording_checksums": [r.checksum for r in recordings_of(c)],
        },
    )
    artifact.file.save(f"transcript-v{document['version']}.json", ContentFile(content), save=False)
    try:
        artifact.save()
    except Exception:
        artifact.file.storage.delete(artifact.file.name)
        raise
    return artifact


def load_transcript(consultation, version: int | None = None) -> dict | None:
    qs = transcripts_of(consultation)
    artifact = qs.filter(version=version).first() if version is not None else qs.first()
    if artifact is None:
        return None
    with artifact.file.open("rb") as f:
        return json.loads(f.read().decode("utf-8"))
