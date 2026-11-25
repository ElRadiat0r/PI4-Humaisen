"""Mode TRANSCRIPTION_MODE=celery, exécuté en « eager » (sans Redis ni worker) : relances et échec final."""

from unittest import mock

from django.test import override_settings

from consultations.commun import AuditEvent
from config.celery import app
from consultations.stt import TranscriptionError
from consultations.stt.fake import FakeTranscriptionProvider

from .helpers import ConsultationTestCase


class FlakyProvider:
    """Échoue `failures` fois, puis répond comme le faux fournisseur."""

    def __init__(self, failures):
        self.failures = failures
        self.calls = 0

    def transcribe(self, audio_path, language=None):
        self.calls += 1
        if self.calls <= self.failures:
            raise TranscriptionError(f"panne passagère n°{self.calls}")
        return FakeTranscriptionProvider().transcribe(audio_path, language)


@override_settings(TRANSCRIPTION_MODE="celery", TRANSCRIPTION_MAX_RETRIES=2, TRANSCRIPTION_RETRY_DELAY_S=0)
class CeleryModeTests(ConsultationTestCase):
    def setUp(self):
        super().setUp()
        self._eager = (app.conf.task_always_eager, app.conf.task_eager_propagates)
        app.conf.task_always_eager = True
        app.conf.task_eager_propagates = False
        self.as_user(self.humai)
        self.cid = self.create()
        self.post(self.cid, "start")
        self.upload(self.cid)

    def tearDown(self):
        app.conf.task_always_eager, app.conf.task_eager_propagates = self._eager
        super().tearDown()

    def end_with(self, provider):
        with mock.patch("consultations.tasks.get_provider", return_value=provider):
            self.post(self.cid, "end")
        return self.client.get(self.url(self.cid)).data

    def test_success_first_try(self):
        provider = FlakyProvider(failures=0)
        data = self.end_with(provider)
        self.assertEqual((data["status"], provider.calls), ("transcribed", 1))

    def test_transient_failures_are_retried(self):
        provider = FlakyProvider(failures=2)  # 1 essai + 2 relances = 3 appels
        data = self.end_with(provider)
        self.assertEqual((data["status"], data["transcript_version"]), ("transcribed", 1))
        self.assertEqual(provider.calls, 3)

    def test_gives_up_after_max_retries(self):
        provider = FlakyProvider(failures=99)
        data = self.end_with(provider)
        self.assertEqual(data["status"], "transcription_failed")
        self.assertEqual(provider.calls, 3)
        self.assertIn("n°3", data["last_error"])
        self.assertEqual(AuditEvent.objects.filter(action="consultation.transcription_failed").count(), 1)

    def test_manual_retry_after_final_failure(self):
        self.end_with(FlakyProvider(failures=99))
        with mock.patch("consultations.tasks.get_provider", return_value=FlakyProvider(failures=0)):
            r = self.post(self.cid, "transcribe")
        self.assertEqual(r.status_code, 202)
        self.assertEqual(self.client.get(self.url(self.cid)).data["status"], "transcribed")
