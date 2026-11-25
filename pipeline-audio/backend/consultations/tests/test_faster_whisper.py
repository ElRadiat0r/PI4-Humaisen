"""Vraie transcription d'un audio fictif avec faster-whisper.

Lente (téléchargement + chargement du modèle) : lancée seulement si RUN_STT_TESTS=1.
    pip install -r requirements-stt.txt
    RUN_STT_TESTS=1 STT_TEST_MODEL=base python manage.py test consultations.tests.test_faster_whisper
"""

import os
import unittest
from pathlib import Path

import jsonschema
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from .helpers import ConsultationTestCase, load_schema

AUDIO = Path(__file__).resolve().parents[3] / "samples" / "audio" / "consultation-fictive-01.wav"


@unittest.skipUnless(os.environ.get("RUN_STT_TESTS") == "1", "RUN_STT_TESTS=1 pour lancer la vraie transcription")
class FasterWhisperEndToEndTests(ConsultationTestCase):
    def test_sample_audio_is_transcribed(self):
        model = os.environ.get("STT_TEST_MODEL", "base")
        with override_settings(STT_PROVIDER="faster-whisper", STT_MODEL=model, STT_LANGUAGE="fr"):
            self.as_user(self.humai)
            cid = self.create()
            self.post(cid, "start")
            self.upload(cid, SimpleUploadedFile(AUDIO.name, AUDIO.read_bytes(), content_type="audio/wav"))
            r = self.post(cid, "end")
            self.assertEqual(r.data["status"], "transcribed", r.data["last_error"])
            doc = self.client.get(self.url(cid, "transcript")).json()
        jsonschema.validate(doc, load_schema())
        self.assertEqual(doc["stt_provider"], "faster-whisper")
        self.assertEqual(doc["language"], "fr")
        text = doc["full_text"].lower()
        for word in ["bail", "dépôt", "garantie"]:
            self.assertIn(word, text)
