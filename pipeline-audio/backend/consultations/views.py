from django.conf import settings
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from . import livekit, services
from .uploads import MaxSizeUploadHandler, upload_too_large
from .commun import record_audit
from .models import InvalidTransition
from .permissions import ALL_ROLES, CLIENT, STAFF_ROLES, RoleNotAllowed, require_role, visible_appointments, visible_consultations
from .serializers import ConsultationCreateSerializer, ConsultationSerializer, RecordingSerializer


def _error(code, detail, http_status):
    return Response({"code": code, "detail": detail}, status=http_status)


class ConsultationViewSet(viewsets.GenericViewSet):
    """API de consultation. Exemples de requêtes et réponses : docs/api-consultation.md."""

    serializer_class = ConsultationSerializer

    def dispatch(self, request, *args, **kwargs):
        # Dépôt d'audio : taille vérifiée AVANT de lire le corps (l'authentification le lirait en entier).
        if request.method == "POST" and request.path.rstrip("/").endswith("/recording"):
            if upload_too_large(request):
                return JsonResponse({"code": "invalid_recording", "detail": "Fichier trop volumineux"}, status=413)
            request.upload_handlers.insert(0, MaxSizeUploadHandler(request))
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        # Une consultation hors de mes droits répond 404 (on ne révèle pas son existence).
        return visible_consultations(self.request.user)

    def handle_exception(self, exc):
        if isinstance(exc, InvalidTransition):
            return _error("invalid_transition", str(exc), status.HTTP_409_CONFLICT)
        if isinstance(exc, services.NotAllowedInState):
            return _error("not_allowed_in_state", str(exc), status.HTTP_409_CONFLICT)
        if isinstance(exc, services.RecordingNotAllowed):
            return _error(
                "recording_not_allowed",
                "Pas de consentement à l'enregistrement pour ce dossier.",
                status.HTTP_403_FORBIDDEN,
            )
        if isinstance(exc, RoleNotAllowed):
            return _error("role_not_allowed", "Votre rôle ne permet pas cette action.", status.HTTP_403_FORBIDDEN)
        if isinstance(exc, livekit.LiveKitUnavailable):
            return _error("livekit_unavailable", "Le serveur d'appel ne répond pas, réessayez.",
                          status.HTTP_503_SERVICE_UNAVAILABLE)
        if isinstance(exc, services.InvalidRecording):
            return _error("invalid_recording", str(exc), status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)

    def _consultation(self, allowed):
        """La consultation de l'URL (404 si invisible), après contrôle du rôle (403 si insuffisant)."""
        consultation = self.get_object()
        self.role = require_role(self.request.user, consultation, allowed)
        # Consentement retiré sans que le module ait été prévenu : on efface avant de servir quoi que ce soit.
        services.refresh_consent(consultation, self.request.user)
        return consultation

    def _body(self, consultation):
        consultation.refresh_from_db()
        body = ConsultationSerializer(consultation).data
        body["my_role"] = self.role
        if self.role == CLIENT:
            # Message technique (chemins du serveur, noms de fichiers) : réservé au HumAI et à l'admin.
            body["last_error"] = ""
        return body

    def _reply(self, consultation, http_status=status.HTTP_200_OK):
        return Response(self._body(consultation), status=http_status)

    # POST /api/consultations/
    def create(self, request):
        data = ConsultationCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        appointment = get_object_or_404(visible_appointments(request.user), pk=data.validated_data["appointment_id"])
        consultation, created = services.create_consultation(appointment, request.user)
        self.role = require_role(request.user, consultation, ALL_ROLES)
        return self._reply(consultation, status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    # GET /api/consultations/{id}/
    def retrieve(self, request, pk=None):
        return self._reply(self._consultation(ALL_ROLES))

    # POST /api/consultations/{id}/start/   (démarrer, ou reprendre après une coupure)
    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        consultation = services.start_consultation(self._consultation(STAFF_ROLES), request.user)
        body = self._body(consultation)
        body["join"] = services.join_info(consultation, request.user, self.role)
        return Response(body)

    # POST /api/consultations/{id}/join/   (jeton pour entrer dans la salle ; rappelable)
    @action(detail=True, methods=["post"])
    def join(self, request, pk=None):
        consultation = self._consultation(ALL_ROLES)
        return Response(services.join_info(consultation, request.user, self.role))

    # POST /api/consultations/{id}/interrupt/   (coupure : l'appel est suspendu, l'audio reçu est gardé)
    @action(detail=True, methods=["post"])
    def interrupt(self, request, pk=None):
        return self._reply(services.interrupt_consultation(self._consultation(STAFF_ROLES), request.user))

    # POST /api/consultations/{id}/end/
    @action(detail=True, methods=["post"])
    def end(self, request, pk=None):
        return self._reply(services.end_consultation(self._consultation(STAFF_ROLES), request.user))

    # POST /api/consultations/{id}/recording/   (multipart, champ « file »)
    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def recording(self, request, pk=None):
        consultation = self._consultation(STAFF_ROLES)
        uploaded = request.FILES.get("file")
        if uploaded is None and getattr(request._request, "upload_too_large", False):
            return _error("invalid_recording", "Fichier trop volumineux", status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        if uploaded is None:
            raise ValidationError({"file": "Fichier audio requis (champ « file »)."})
        services.add_recording(consultation, uploaded, request.user)
        return self._reply(consultation, status.HTTP_201_CREATED)

    # GET /api/consultations/{id}/recordings/
    @action(detail=True, methods=["get"])
    def recordings(self, request, pk=None):
        artifacts = services.recordings_of(self._consultation(STAFF_ROLES))
        return Response(RecordingSerializer(artifacts, many=True, context={"request": request}).data)

    # GET /api/consultations/{id}/recordings/{part}/
    @action(detail=True, methods=["get"], url_path=r"recordings/(?P<part>\d+)")
    def recording_file(self, request, pk=None, part=None):
        consultation = self._consultation(STAFF_ROLES)
        artifact = get_object_or_404(services.recordings_of(consultation), version=int(part))
        record_audit(request.user, "consultation.recording_downloaded", consultation, part=artifact.version)
        # Type déduit de l'extension (liste fermée), jamais celui déclaré à l'envoi : un « audio » piégé ne peut
        # pas être servi comme page HTML. Toujours en pièce jointe.
        return FileResponse(
            artifact.file.open("rb"),
            as_attachment=True,
            filename=artifact.file.name.rsplit("/", 1)[-1],
            content_type=services.audio_content_type(artifact.file.name),
        )

    # POST /api/consultations/{id}/transcribe/   (relance après échec, ou nouvelle version)
    @action(detail=True, methods=["post"])
    def transcribe(self, request, pk=None):
        consultation = services.request_transcription(self._consultation(STAFF_ROLES), request.user)
        return self._reply(consultation, status.HTTP_202_ACCEPTED)

    # GET /api/consultations/{id}/transcript/?version=N
    @action(detail=True, methods=["get"])
    def transcript(self, request, pk=None):
        consultation = self._consultation(STAFF_ROLES)
        version = request.query_params.get("version")
        if version is not None and not (version.isascii() and version.isdigit()):  # « ² » est un isdigit()
            raise ValidationError({"version": "Entier attendu."})
        document = services.load_transcript(consultation, int(version) if version is not None else None)
        if document is None:
            return _error("no_transcript", "Aucun transcript disponible.", status.HTTP_404_NOT_FOUND)
        record_audit(request.user, "consultation.transcript_read", consultation, version=document["version"])
        return Response(document)


# POST /api/webhooks/livekit/   (appelé par le serveur LiveKit, authentifié par sa signature, pas par un utilisateur)
@csrf_exempt
@require_POST
def livekit_webhook(request):
    if not livekit.enabled():
        raise Http404()
    try:
        body = request.body.decode("utf-8")
    except UnicodeDecodeError:
        return JsonResponse({"code": "invalid_body", "detail": "Corps de notification illisible."}, status=400)
    try:
        result = livekit.handle_webhook(body, request.headers.get("Authorization", ""))
    except livekit.InvalidWebhook:
        return JsonResponse({"code": "invalid_signature", "detail": "Signature LiveKit invalide."}, status=401)
    return JsonResponse({"result": result})


# GET /test-appel/   (développement uniquement : page pour essayer un appel à deux dans deux onglets)
def test_call_page(request):
    if not settings.DEBUG:
        raise Http404()
    return render(request, "consultations/test_appel.html")
