"""Appel en direct avec LiveKit : une salle par consultation, un jeton par participant, une piste enregistrée par
participant (« auto track egress »), puis transcription quand toutes les pistes sont arrivées.

Sans LIVEKIT_URL / clés : tout est sans effet (jeton nul, aucun enregistrement automatique) et le dépôt manuel
d'un fichier reste possible. Sans LIVEKIT_EGRESS_DIR / LIVEKIT_RECORDINGS_DIR : appel en direct sans enregistrement
automatique.

Flux :
1. /start/ crée la salle (avec enregistrement automatique de chaque piste si le consentement le permet) ;
2. /join/ donne à chacun un jeton (identité « client-12 », « humai-7 »...) ;
3. LiveKit écrit un fichier .ogg par piste et prévient par webhook (egress_ended) ; on le range comme morceau,
   avec son locuteur et son heure de début réelle ;
4. /end/ ferme la salle ; la transcription part quand plus aucun enregistrement n'est attendu.
Les webhooks ne sont pas garantis : `synchroniser_livekit` (et /end/) relit l'état des enregistrements chez LiveKit.
"""

import asyncio
import base64
import hashlib
import logging
import os
import posixpath
import re
from datetime import UTC, datetime, timedelta

from asgiref.sync import async_to_sync
from django.conf import settings
from django.core.files import File
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .commun import project_allows_recording

logger = logging.getLogger(__name__)

ROLE_LABELS = {"client": "Client", "humai": "HumAI", "admin": "Admin"}  # pas de nom réel envoyé à LiveKit
IDENTITY_SEPARATOR = "__"  # dans le nom des fichiers : {identité}__{piste}__{heure}
# Identifiant d'enregistrement LiveKit (« EG_… ») : il sert à nommer un fichier, rien d'autre n'est accepté.
EGRESS_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,100}")
# L'egress écrit une piste audio (Opus) en .ogg ; une piste vidéo ou un partage d'écran en .webm / .mp4.
AUDIO_TRACK_EXTENSIONS = {".ogg"}


class LiveKitUnavailable(Exception):
    """Le serveur LiveKit ne répond pas ou refuse la requête."""


class InvalidWebhook(Exception):
    """Notification sans signature valide."""


def enabled() -> bool:
    return bool(settings.LIVEKIT_URL and settings.LIVEKIT_API_KEY and settings.LIVEKIT_API_SECRET)


def recording_enabled() -> bool:
    return enabled() and bool(settings.LIVEKIT_EGRESS_DIR and settings.LIVEKIT_RECORDINGS_DIR)


def identity(user, role) -> str:
    return f"{role}-{user.pk}"


def role_from_identity(value: str) -> str | None:
    role = value.split("-", 1)[0]
    return role if role in ROLE_LABELS else None


# --- API serveur ------------------------------------------------------------------------------------------------


class Api:
    """Fine couche synchrone au-dessus de livekit-api (qui est asynchrone). Remplacée par un faux dans les tests."""

    def _call(self, fn, ignore=()):
        """Exécute un appel. Les erreurs du serveur dont le code est dans `ignore` (ex. « not_found » pour une salle
        déjà supprimée) valent succès. Panne réseau ou refus du serveur : LiveKitUnavailable. Toute autre exception
        (bogue, SDK incompatible) remonte telle quelle au lieu d'être prise pour une panne."""
        import aiohttp
        from google.protobuf.message import DecodeError
        from livekit import api

        async def run():
            async with api.LiveKitAPI(settings.LIVEKIT_API_URL, settings.LIVEKIT_API_KEY,
                                      settings.LIVEKIT_API_SECRET) as lk:
                return await fn(lk)

        try:
            return async_to_sync(run)()
        except api.TwirpError as exc:
            if exc.code in ignore:
                return None
            raise LiveKitUnavailable(str(exc)) from exc
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, DecodeError) as exc:
            # DecodeError : une réponse qui n'est pas du protobuf (proxy mal configuré devant LiveKit)
            raise LiveKitUnavailable(f"{type(exc).__name__}: {exc}") from exc

    def create_room(self, name, egress_filepath=None):
        from livekit import api

        request = api.CreateRoomRequest(
            name=name,
            empty_timeout=settings.LIVEKIT_EMPTY_TIMEOUT_S,
            departure_timeout=settings.LIVEKIT_DEPARTURE_TIMEOUT_S,
            max_participants=3,  # client, HumAI, et éventuellement un admin qui écoute
        )
        if egress_filepath:
            # disable_manifest : demandé, mais livekit-server 1.9 ne le transmet pas pour les pistes ; le manifeste
            # ({egress_id}.json : salle, identité, heures) est donc aussi effacé avec la piste (_remove_after_commit).
            request.egress.CopyFrom(api.RoomEgress(
                tracks=api.AutoTrackEgress(filepath=egress_filepath, disable_manifest=True)))
        return self._call(lambda lk: lk.room.create_room(request))

    def delete_room(self, name):
        from livekit import api

        return self._call(lambda lk: lk.room.delete_room(api.DeleteRoomRequest(room=name)), ignore={"not_found"})

    def room_exists(self, name) -> bool:
        from livekit import api

        response = self._call(lambda lk: lk.room.list_rooms(api.ListRoomsRequest(names=[name])))
        return bool(response.rooms)

    def list_egress(self, room_name) -> list:
        from livekit import api

        response = self._call(lambda lk: lk.egress.list_egress(api.ListEgressRequest(room_name=room_name)))
        return list(response.items)

    def stop_egress(self, egress_id):
        from livekit import api

        # Déjà fini entre la liste et l'arrêt : rien à faire.
        return self._call(lambda lk: lk.egress.stop_egress(api.StopEgressRequest(egress_id=egress_id)),
                          ignore={"not_found", "failed_precondition"})


def _api() -> Api:
    return Api()


# --- Salle et jetons --------------------------------------------------------------------------------------------


def egress_filepath(consultation) -> str | None:
    """Gabarit du chemin des fichiers, vu par le conteneur egress. None = pas d'enregistrement automatique."""
    if not (recording_enabled() and consultation.recording_allowed):
        return None
    sep = IDENTITY_SEPARATOR
    return posixpath.join(settings.LIVEKIT_EGRESS_DIR, consultation.room_name,
                          f"{{publisher_identity}}{sep}{{track_id}}{sep}{{time}}")


def _fresh(consultation):
    from .models import Consultation

    return Consultation.objects.select_related("appointment__project").get(pk=consultation.pk)


def _forget_room(room_name):
    from .models import Consultation

    Consultation.objects.filter(room_name=room_name).update(room_recording=None, room_sid="")


def ensure_room(consultation):
    """Crée la salle si besoin (sans effet si elle existe). La salle doit exister avant que quiconque s'y connecte :
    c'est elle qui porte l'enregistrement automatique (le serveur doit avoir room.auto_create: false).

    - L'état est relu en base (jamais un objet périmé).
    - Si la salle ouverte n'a pas la bonne consigne (consentement donné pendant une coupure), elle est remplacée :
      LiveKit ne permet pas de changer la consigne d'une salle existante. Mémorisé en base (`room_recording`) : un
      échec en route est rattrapé au /join/ suivant.
    - Le consentement est relu APRÈS avoir créé une salle qui enregistre : un retrait validé pendant ce temps arrête
      aussitôt l'enregistrement (LiveKitUnavailable si l'arrêt échoue : personne n'entre, arrêt à refaire).
    Renvoie la consultation relue."""
    from .models import Consultation

    c = _fresh(consultation)
    template = egress_filepath(c)
    if c.room_recording is not None and c.room_recording != bool(template):
        _api().delete_room(c.room_name)
        _forget_room(c.room_name)
    room = _api().create_room(c.room_name, template)
    Consultation.objects.filter(pk=c.pk).update(room_recording=bool(template),
                                                room_sid=getattr(room, "sid", "") or "")
    if template:
        again = _fresh(c)
        if not (again.recording_allowed and project_allows_recording(again.project)):
            if not stop_recordings(c.room_name):
                Consultation.objects.filter(pk=c.pk).update(livekit_stop_pending=True)
                raise LiveKitUnavailable("Arrêt de l'enregistrement impossible : nouvel essai au prochain /join/")
            return _fresh(c)
    return _fresh(c)


def join_info(consultation, user, role) -> dict:
    info = {"room_name": consultation.room_name, "url": None, "token": None, "identity": None,
            "recording": False}
    if not enabled():
        return info
    from livekit import api

    if _fresh(consultation).livekit_stop_pending and not retry_pending_stop(consultation):
        # Le consentement a été retiré mais la salle enregistre peut-être encore : personne n'y entre.
        raise LiveKitUnavailable("Arrêt de l'enregistrement en attente")
    consultation = ensure_room(consultation)
    who = identity(user, role)
    token = (
        api.AccessToken(settings.LIVEKIT_API_KEY, settings.LIVEKIT_API_SECRET)
        .with_identity(who)
        .with_name(ROLE_LABELS[role])
        .with_attributes({"role": role})
        .with_grants(api.VideoGrants(
            room_join=True,
            room=consultation.room_name,
            can_publish=role != "admin",  # l'admin peut écouter, pas parler (il ne serait pas enregistré)
            # Micro seulement : une caméra ou un partage d'écran serait enregistré lui aussi (une piste par source)
            # et n'a rien à faire dans une consultation audio.
            can_publish_sources=["microphone"],
            can_publish_data=False,
            can_subscribe=True,
        ))
        .with_ttl(timedelta(seconds=settings.LIVEKIT_TOKEN_TTL_S))
        .to_jwt()
    )
    info.update(url=settings.LIVEKIT_URL, token=token, identity=who,
                recording=egress_filepath(consultation) is not None)
    return info


def on_call_started(consultation):
    """Prépare la salle dès le démarrage. En cas d'échec, /join/ réessaiera (la salle est vérifiée à chaque /join/)."""
    if not enabled():
        return
    try:
        ensure_room(consultation)
    except LiveKitUnavailable:
        logger.warning("Salle %s non préparée au démarrage (nouvel essai à /join/)", consultation.room_name,
                       exc_info=True)


def close_room(consultation):
    """Fin de l'appel : déconnecte tout le monde (ce qui termine les enregistrements) et relit leur état."""
    if not enabled() or not consultation.room_name:
        return
    try:
        _api().delete_room(consultation.room_name)
        _forget_room(consultation.room_name)
    except LiveKitUnavailable:
        logger.warning("Fermeture de la salle %s impossible", consultation.room_name, exc_info=True)
    sync_egresses(consultation, start_transcription=False)


def stop_recordings(room_name) -> bool:
    """Consentement retiré : arrête tout enregistrement en cours et supprime la salle. La salle porte la consigne
    « enregistrer chaque piste » et LiveKit ne permet pas de la retirer : sans suppression, une piste republiée
    (reconnexion, reprise) serait de nouveau enregistrée. /join/ recrée ensuite une salle sans enregistrement.
    Renvoie False si LiveKit n'a pas pu être joint (à refaire : livekit_stop_pending)."""
    if not (enabled() and room_name):
        return True
    done = True
    if recording_enabled():
        try:
            for info in _api().list_egress(room_name):
                if _status_name(info.status) in {"EGRESS_STARTING", "EGRESS_ACTIVE"}:
                    _api().stop_egress(info.egress_id)
        except LiveKitUnavailable:
            logger.error("Arrêt des enregistrements de %s impossible", room_name, exc_info=True)
            done = False
    try:  # même si l'arrêt a échoué : supprimer la salle termine aussi ses enregistrements
        _api().delete_room(room_name)
        _forget_room(room_name)
    except LiveKitUnavailable:
        logger.error("Suppression de la salle %s impossible", room_name, exc_info=True)
        done = False
    return done


def retry_pending_stop(consultation) -> bool:
    """Refait l'arrêt d'enregistrement qui avait échoué (LiveKit injoignable au retrait du consentement)."""
    from .models import Consultation

    if not stop_recordings(consultation.room_name):
        return False
    Consultation.objects.filter(pk=consultation.pk).update(livekit_stop_pending=False)
    return True


def remove_leftover_files(room_name):
    """Efface les fichiers de pistes encore présents dans le dossier de l'egress pour cette salle (consentement
    retiré, ou fichier arrivé trop tard pour être rangé)."""
    if not (settings.LIVEKIT_RECORDINGS_DIR and room_name):
        return
    base = os.path.realpath(settings.LIVEKIT_RECORDINGS_DIR)
    folder = os.path.realpath(os.path.join(base, room_name))
    if os.path.commonpath([base, folder]) != base or folder == base or not os.path.isdir(folder):
        return
    for name in os.listdir(folder):
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            logger.warning("Impossible d'effacer %s", os.path.join(folder, name), exc_info=True)
    try:
        os.rmdir(folder)
    except OSError:
        pass


# --- Enregistrements --------------------------------------------------------------------------------------------


def recordings_pending(consultation) -> bool:
    """Des fichiers sont-ils encore attendus ? (enregistrement en cours, ou fini mais pas encore rangé).
    Pendant l'appel, toujours oui s'il y en a. Après la fin, on attend au plus LIVEKIT_EGRESS_GRACE_S (webhook perdu
    et LiveKit injoignable) avant de transcrire avec ce qui est arrivé."""
    if not recording_enabled():
        return False
    from .models import LiveKitEgress

    waiting = ~Q(status__in=LiveKitEgress.FINAL_STATUSES) | Q(status__in=LiveKitEgress.INGESTIBLE_STATUSES,
                                                               ingest_state="")
    if not consultation.egresses.filter(waiting).exists():
        return False
    if consultation.ended_at is None:
        return True
    return timezone.now() - consultation.ended_at < timedelta(seconds=settings.LIVEKIT_EGRESS_GRACE_S)


def _status_name(value) -> str:
    from livekit import api

    return api.EgressStatus.Name(value)


def _ns_to_datetime(ns) -> datetime | None:
    return datetime.fromtimestamp(ns / 1e9, tz=UTC) if ns else None


def upsert_egress(info):
    """Range (ou met à jour) un enregistrement d'après les informations de LiveKit. None si la salle est inconnue."""
    from .models import Consultation, LiveKitEgress

    consultation = Consultation.objects.filter(room_name=info.room_name).first() if info.room_name else None
    if consultation is None or not EGRESS_ID_RE.fullmatch(info.egress_id):
        return None
    file_result = info.file_results[0] if info.file_results else None
    filename = posixpath.basename(file_result.filename) if file_result else ""
    who = filename.split(IDENTITY_SEPARATOR)[0] if IDENTITY_SEPARATOR in filename else ""
    existing = LiveKitEgress.objects.select_for_update().filter(egress_id=info.egress_id).first()
    defaults = {
        "consultation": consultation,
        "status": _status_name(info.status),
        "track_id": info.track.track_id if info.HasField("track") else "",
        # Une notification suivante sans erreur n'efface pas la raison d'un refus déjà notée.
        "error": info.error or (existing.error if existing else ""),
    }
    if who:
        defaults["participant_identity"] = who
    if file_result:
        defaults["location"] = file_result.location or file_result.filename
        defaults["media_started_at"] = _ns_to_datetime(file_result.started_at)
    if existing and existing.is_final and defaults["status"] not in LiveKitEgress.FINAL_STATUSES:
        return existing  # notification « en cours » arrivée après la fin : ignorée
    egress, _ = LiveKitEgress.objects.update_or_create(egress_id=info.egress_id, defaults=defaults)
    return egress


def local_file_for(location: str, room_name: str) -> str | None:
    """Chemin du fichier côté Django : le dossier de l'egress (LIVEKIT_EGRESS_DIR) est monté dans
    LIVEKIT_RECORDINGS_DIR. Refuse tout chemin hors du dossier de LA salle de l'enregistrement (remontée « .. »,
    lien symbolique, fichier d'une autre consultation)."""
    if not (location and room_name):
        return None
    egress_dir = settings.LIVEKIT_EGRESS_DIR.rstrip("/") + "/"
    if not location.startswith(f"{egress_dir}{room_name}/"):
        return None
    relative = location[len(egress_dir):]
    room_dir = os.path.realpath(os.path.join(settings.LIVEKIT_RECORDINGS_DIR, room_name))
    path = os.path.realpath(os.path.join(settings.LIVEKIT_RECORDINGS_DIR, *relative.split("/")))
    if path == room_dir or os.path.commonpath([room_dir, path]) != room_dir:
        return None
    return path


def ingest(egress):
    """Range le fichier d'un enregistrement fini comme morceau de la consultation (une seule fois)."""
    from . import services

    if egress.ingest_state or egress.status not in egress.INGESTIBLE_STATUSES:
        return
    path = local_file_for(egress.location, egress.consultation.room_name)
    if path is None or not os.path.exists(path):
        _skip(egress, f"Fichier introuvable : {egress.location}")
        return
    if os.path.splitext(path)[1].lower() not in AUDIO_TRACK_EXTENSIONS:
        # Piste vidéo (caméra, partage d'écran) : le jeton ne le permet pas, mais par prudence on ne la range
        # jamais comme « audio » (elle ferait échouer la transcription à chaque essai).
        _skip(egress, "Piste non audio : fichier effacé")
        _remove_after_commit(path, egress.egress_id)
        return
    role = role_from_identity(egress.participant_identity)
    speaker = role if role in {"client", "humai"} else "unknown"
    try:
        with open(path, "rb") as handle:
            artifact = services.add_recording(
                egress.consultation,
                File(handle, name=os.path.basename(path)),
                None,
                source="livekit",
                speaker=speaker,
                started_at=egress.media_started_at,
                extra_provenance={"egress_id": egress.egress_id, "participant": egress.participant_identity,
                                  "track_id": egress.track_id},
                auto_transcribe=False,
            )
    except services.RecordingNotAllowed:
        _skip(egress, "Consentement absent : fichier effacé")
        _remove_after_commit(path, egress.egress_id)
        return
    except (services.NotAllowedInState, services.InvalidRecording) as exc:
        _skip(egress, f"{exc} : fichier effacé")
        _remove_after_commit(path, egress.egress_id)  # pas de copie d'audio orpheline chez l'egress
        return
    egress.ingest_state = "ingested"
    egress.recording_part = artifact.version
    egress.save(update_fields=["ingest_state", "recording_part", "updated_at"])
    _remove_after_commit(path, egress.egress_id)  # la copie rangée suffit : pas de double des données


def discard(egress):
    """Enregistrement en échec ou annulé : rien à transcrire, mais un fichier partiel a pu être écrit : il est effacé
    (sinon il resterait sur le disque, hors de toute purge)."""
    if egress.ingest_state:
        return
    path = local_file_for(egress.location, egress.consultation.room_name)
    reason = f"Enregistrement {egress.status}"
    if path and os.path.exists(path):
        _remove_after_commit(path, egress.egress_id)
        reason += " : fichier partiel effacé"
    _skip(egress, reason)


def _skip(egress, reason):
    logger.warning("Enregistrement %s non rangé : %s", egress.egress_id, reason)
    egress.ingest_state = "skipped"
    egress.error = (egress.error + " | " if egress.error else "") + reason
    egress.save(update_fields=["ingest_state", "error", "updated_at"])


def _remove_after_commit(path, egress_id=""):
    """Après validation : efface la piste, son manifeste ({egress_id}.json) et le dossier de la salle s'il est vide."""
    def remove():
        folder = os.path.dirname(path)
        manifest = os.path.join(folder, f"{egress_id}.json") if egress_id else None
        for target in filter(None, [path, manifest]):
            try:
                os.remove(target)
            except FileNotFoundError:
                pass
            except OSError:
                logger.warning("Impossible d'effacer %s", target, exc_info=True)
        if os.path.realpath(folder) != os.path.realpath(settings.LIVEKIT_RECORDINGS_DIR):
            try:
                os.rmdir(folder)
            except OSError:
                pass  # encore d'autres pistes dedans

    transaction.on_commit(remove)


def handle_egress_info(info, *, start_transcription=True):
    egress = upsert_egress(info)
    if egress is None:
        return None
    if egress.status in egress.INGESTIBLE_STATUSES:
        ingest(egress)
    elif egress.is_final:
        discard(egress)
    if start_transcription and egress.is_final:
        from . import services

        services.maybe_start_transcription(egress.consultation)
    return egress


def sync_egresses(consultation, *, start_transcription=True) -> int:
    """Réconciliation : relit chez LiveKit l'état des enregistrements de la salle (au cas où un webhook s'est perdu)."""
    if not recording_enabled() or not consultation.room_name:
        return 0
    try:
        infos = _api().list_egress(consultation.room_name)
    except LiveKitUnavailable:
        logger.warning("Réconciliation impossible pour %s", consultation.room_name, exc_info=True)
        infos = []  # on continue : passé le délai de grâce, la transcription part avec ce qui est arrivé
    for info in infos:
        with transaction.atomic():
            handle_egress_info(info, start_transcription=False)
    if start_transcription:
        from . import services

        services.maybe_start_transcription(consultation)
    return len(infos)


def sweep_orphan_files() -> int:
    """Efface les dossiers de pistes que plus rien n'attend : appel transcrit, en échec ou clos (piste arrivée après
    coup, webhook perdu), ou salle inconnue. Ne touche jamais un appel en cours, coupé ou terminé sans transcription
    (le fichier peut être la seule copie de l'audio : il reste récupérable), ni un dossier dont un fichier a bougé
    depuis moins d'un délai de grâce. Renvoie le nombre de dossiers effacés."""
    from .models import Consultation, Status

    base = settings.LIVEKIT_RECORDINGS_DIR
    if not (recording_enabled() and os.path.isdir(base)):
        return 0
    keep = {Status.IN_PROGRESS, Status.INTERRUPTED, Status.ENDED}
    grace_s = settings.LIVEKIT_EGRESS_GRACE_S
    removed = 0
    for room_name in os.listdir(base):
        folder = os.path.join(base, room_name)
        try:
            if not os.path.isdir(folder):
                continue
            c = Consultation.objects.filter(room_name=room_name).first()
            if c and c.status in keep:
                continue
            times = [os.path.getmtime(os.path.join(folder, name)) for name in os.listdir(folder)]
            if times and timezone.now().timestamp() - max(times) < grace_s:
                continue
        except OSError:  # fichier rangé entre-temps, dossier illisible : on verra au prochain passage
            logger.warning("Dossier de pistes %s non examiné", folder, exc_info=True)
            continue
        remove_leftover_files(room_name)
        removed += 1
    return removed


# --- Webhook ----------------------------------------------------------------------------------------------------


def handle_webhook(body: str, auth_header: str) -> str:
    """Vérifie et traite une notification LiveKit. Idempotent : une notification déjà vue est ignorée.
    Renvoie « ok », « duplicate » ou « ignored ». Lève InvalidWebhook si la signature est mauvaise."""
    from livekit import api

    from . import services
    from .models import Consultation, LiveKitWebhookEvent, Status

    receiver = api.WebhookReceiver(api.TokenVerifier(settings.LIVEKIT_API_KEY, settings.LIVEKIT_API_SECRET))
    try:
        event = receiver.receive(body, auth_header.removeprefix("Bearer ").strip())
    except Exception as exc:  # signature, expiration, empreinte du corps
        raise InvalidWebhook(str(exc)) from exc

    event_id = event.id or "sha256:" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
    room_name = event.room.name or event.egress_info.room_name
    with transaction.atomic():
        _, created = LiveKitWebhookEvent.objects.get_or_create(
            event_id=event_id, defaults={"event": event.event, "room_name": room_name})
        if not created:
            return "duplicate"
        if event.event in {"egress_started", "egress_updated", "egress_ended"}:
            return "ok" if handle_egress_info(event.egress_info) else "ignored"
        if event.event == "room_finished":
            # Tout le monde est parti sans que l'appel soit terminé : c'est une coupure (reprise par /start/).
            consultation = Consultation.objects.filter(room_name=room_name, status=Status.IN_PROGRESS).first()
            if consultation and _call_was_left(consultation, room_name, event.room.sid):
                services.interrupt_consultation(consultation, None, reason="room_finished")
                return "ok"
        return "ignored"


def _call_was_left(consultation, room_name, room_sid="") -> bool:
    """La fermeture de salle signifie-t-elle que les participants sont partis ?
    Non s'il s'agit d'une salle déjà remplacée (identifiant différent de la salle actuelle, ou salle qui existe de
    nouveau : notification en retard), ni si personne n'est jamais venu (salle fermée faute de participants :
    l'appel reste ouvert, /join/ recrée la salle)."""
    from .models import LiveKitWebhookEvent

    if room_sid and consultation.room_sid and room_sid != consultation.room_sid:
        return False

    joined = LiveKitWebhookEvent.objects.filter(room_name=room_name, event="participant_joined",
                                                received_at__gte=consultation.started_at).exists()
    if not joined:
        return False
    try:
        return not _api().room_exists(room_name)
    except LiveKitUnavailable:
        return True  # dans le doute : coupure (la reprise par /start/ reste possible)
