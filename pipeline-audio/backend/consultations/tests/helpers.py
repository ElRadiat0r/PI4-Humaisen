import io
import json
import shutil
import tempfile
import wave
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APITransactionTestCase

from consultations.commun import Appointment, Project

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "docs" / "contrats" / "transcript.schema.json"
SAMPLES_DIR = Path(__file__).resolve().parents[3] / "samples" / "transcripts"


def load_schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def silent_wav(name="appel.wav", seconds=1):
    """Petit WAV silencieux : aucune voix, aucune donnée personnelle."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000 * seconds)
    return SimpleUploadedFile(name, buf.getvalue(), content_type="audio/wav")


# Réglages fixés : les tests ne dépendent pas du .env du développeur (mode celery, vrai serveur LiveKit...).
# Une sous-classe peut en remplacer certains avec son propre @override_settings (Django fusionne, la sous-classe gagne).
@override_settings(
    STT_PROVIDER="fake", STT_LANGUAGE="fr", TRANSCRIPTION_MODE="sync", RECORDING_RETENTION_DAYS=0,
    LIVEKIT_URL="", LIVEKIT_API_URL="", LIVEKIT_API_KEY="", LIVEKIT_API_SECRET="", LIVEKIT_EGRESS_DIR="",
    LIVEKIT_RECORDINGS_DIR="",
)
class ConsultationTestCase(APITransactionTestCase):
    """Crée un dossier fictif : un client, un HumAI, un inconnu et un admin.

    TransactionTestCase : pas de transaction englobante, donc transaction.on_commit s'exécute
    tout de suite, exactement comme en production (la transcription « sync » a lieu avant la réponse).
    """

    consent = True

    def setUp(self):
        self._media = tempfile.mkdtemp()
        self._override = override_settings(MEDIA_ROOT=self._media)
        self._override.enable()
        User = get_user_model()
        # Sans mot de passe (les tests s'authentifient par force_authenticate) : évite le hachage volontairement
        # lent de Django, qui faisait durer la suite 2 minutes.
        self.client_user = User.objects.create_user("client_fictif")
        self.humai = User.objects.create_user("humai_fictif")
        self.stranger = User.objects.create_user("inconnu")
        self.admin = User.objects.create_user("admin", is_staff=True)
        self.project = Project.objects.create(
            owner=self.client_user, problem_statement="Question fictive", recording_consent=self.consent
        )
        self.appointment = Appointment.objects.create(project=self.project, expert=self.humai)

    def tearDown(self):
        self._override.disable()
        shutil.rmtree(self._media, ignore_errors=True)

    def as_user(self, user):
        self.client.force_authenticate(user)

    def url(self, consultation_id, action=""):
        return f"/api/consultations/{consultation_id}/" + (f"{action}/" if action else "")

    def create(self):
        r = self.client.post("/api/consultations/", {"appointment_id": str(self.appointment.id)}, format="json")
        assert r.status_code in (200, 201), r.content
        return r.data["id"]

    def post(self, cid, action, **kwargs):
        return self.client.post(self.url(cid, action), **kwargs)

    def upload(self, cid, file=None):
        return self.post(cid, "recording", data={"file": file or silent_wav()}, format="multipart")
