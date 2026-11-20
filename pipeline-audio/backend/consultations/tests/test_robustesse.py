"""Non-régression des défauts trouvés à la revue du 2026-11-20, et garde-fous ajoutés ensuite."""

import io
import os
import threading
import unittest
from datetime import timedelta
from unittest import mock

from django.core.checks import run_checks
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from django.utils import timezone

from consultations import services
from consultations.commun import Artifact, AuditEvent
from consultations.models import Consultation
from consultations.stt import PermanentTranscriptionError
from consultations.stt.fake import FakeTranscriptionProvider

from .helpers import ConsultationTestCase, silent_wav


class CallFlowTests(ConsultationTestCase):
    def test_second_participant_and_reload_can_join(self):
        """Avant : le 2e participant appelait /start/ et prenait un 409. Maintenant /join/ est rappelable."""
        self.as_user(self.humai)
        cid = self.create()
        self.assertEqual(self.post(cid, "start").status_code, 200)
        for user in [self.client_user, self.client_user, self.humai]:  # client, page rechargée, HumAI
            self.as_user(user)
            r = self.post(cid, "join")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.data["room_name"], f"consultation-{cid}")

    def test_join_before_start_is_refused(self):
        self.as_user(self.client_user)
        cid = self.create()
        r = self.post(cid, "join")
        self.assertEqual((r.status_code, r.data["code"]), (409, "not_allowed_in_state"))

    def test_stranger_cannot_join(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.as_user(self.stranger)
        self.assertEqual(self.post(cid, "join").status_code, 404)

    def test_interrupt_then_resume_keeps_parts(self):
        """Avant : aucune route ne menait à « interrupted »."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid, silent_wav("avant.wav"))
        r = self.post(cid, "interrupt")
        self.assertEqual((r.status_code, r.data["status"]), (200, "interrupted"))
        self.assertEqual(self.post(cid, "join").status_code, 409)  # on ne rejoint pas un appel coupé
        self.assertEqual(self.post(cid, "start").data["status"], "in_progress")  # reprise
        self.upload(cid, silent_wav("apres.wav"))
        r = self.post(cid, "end")
        self.assertEqual((r.data["status"], r.data["recordings_count"]), ("transcribed", 2))
        self.assertIn("consultation.interrupted", AuditEvent.objects.values_list("action", flat=True))


class ConsentTests(ConsultationTestCase):
    def files_on_disk(self):
        return [f for _, _, files in os.walk(self._media) for f in files]

    def withdraw(self):
        self.project.recording_consent = False
        self.project.save()

    def test_withdrawn_between_two_parts_erases_the_first(self):
        """Avant : consultation close « sans enregistrement » mais le morceau 1 restait téléchargeable."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "interrupt")
        self.withdraw()
        r = self.post(cid, "start")
        self.assertFalse(r.data["recording_allowed"])
        self.assertEqual(r.data["recordings_count"], 0)
        self.assertEqual(self.post(cid, "end").data["status"], "closed_no_recording")
        self.assertEqual(Artifact.objects.count(), 0)
        self.assertEqual(self.files_on_disk(), [])
        self.assertEqual(self.client.get(self.url(cid, "recordings/1")).status_code, 404)

    def test_withdrawn_during_call_refuses_upload_and_erases(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.withdraw()
        r = self.upload(cid)
        self.assertEqual((r.status_code, r.data["code"]), (403, "recording_not_allowed"))
        self.assertEqual(Artifact.objects.count(), 0)  # l'effacement est conservé malgré le refus
        self.assertEqual(self.post(cid, "end").data["status"], "closed_no_recording")

    def test_withdrawn_after_transcription_erases_everything(self):
        """T3 appelle on_consent_withdrawn() quand le client retire son consentement."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "end")
        self.assertEqual(Artifact.objects.count(), 2)  # 1 enregistrement + 1 transcript
        self.withdraw()
        self.assertEqual(services.on_consent_withdrawn(self.project), 1)
        c = Consultation.objects.get(pk=cid)
        self.assertEqual((c.status, c.transcript_version, c.recording_allowed), ("closed_no_recording", 0, False))
        self.assertEqual(Artifact.objects.count(), 0)
        self.assertEqual(self.files_on_disk(), [])
        event = AuditEvent.objects.get(action="consultation.recordings_purged")
        self.assertEqual((event.data["recordings"], event.data["transcripts"]), (1, 1))
        self.assertEqual(services.on_consent_withdrawn(self.project), 0)  # rien à refaire

    def test_withdrawn_before_retranscription_is_refused(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "end")
        self.withdraw()
        r = self.post(cid, "transcribe")
        self.assertEqual((r.status_code, r.data["code"]), (403, "recording_not_allowed"))
        self.assertEqual(Artifact.objects.count(), 0)

    def test_withdrawn_while_transcribing_saves_nothing(self):
        """Le consentement est retiré pendant que le moteur travaille : le résultat est jeté."""
        project = self.project

        class WithdrawingProvider(FakeTranscriptionProvider):
            def transcribe(self, audio_path, language=None):
                project.recording_consent = False
                project.save()
                return super().transcribe(audio_path, language)

        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        with mock.patch("consultations.tasks.get_provider", return_value=WithdrawingProvider()):
            r = self.post(cid, "end")
        self.assertEqual(r.data["status"], "closed_no_recording")
        self.assertEqual(Artifact.objects.count(), 0)


class UploadTests(ConsultationTestCase):
    def setUp(self):
        super().setUp()
        self.as_user(self.humai)
        self.cid = self.create()
        self.post(self.cid, "start")

    def test_fake_wav_is_refused(self):
        """Avant : un fichier quelconque nommé .wav était accepté, puis échouait (3 fois) à la transcription."""
        r = self.upload(self.cid, SimpleUploadedFile("faux.wav", b"pas du tout de l'audio", content_type="audio/wav"))
        self.assertEqual((r.status_code, r.data["code"]), (400, "invalid_recording"))
        self.assertEqual(Artifact.objects.count(), 0)

    def test_known_containers_are_accepted(self):
        headers = {"a.ogg": b"OggS\x00\x02" + b"\x00" * 20, "a.mp3": b"ID3\x04" + b"\x00" * 20,
                   "a.webm": b"\x1aE\xdf\xa3" + b"\x00" * 20, "a.m4a": b"\x00\x00\x00\x20ftypM4A " + b"\x00" * 12,
                   "a.flac": b"fLaC" + b"\x00" * 20}
        for name, content in headers.items():
            with self.subTest(name):
                r = self.upload(self.cid, SimpleUploadedFile(name, content))
                self.assertEqual(r.status_code, 201, r.data)

    def test_checksum_and_size_are_recorded(self):
        import hashlib

        wav = silent_wav()
        content = wav.read()
        wav.seek(0)
        self.upload(self.cid, wav)
        artifact = Artifact.objects.get()
        self.assertEqual(artifact.checksum, hashlib.sha256(content).hexdigest())
        self.assertEqual(artifact.provenance["size_bytes"], len(content))

    def test_failed_row_leaves_no_orphan_file(self):
        with mock.patch.object(Artifact, "save", side_effect=RuntimeError("base indisponible")):
            with self.assertRaises(RuntimeError):
                services.add_recording(Consultation.objects.get(pk=self.cid), silent_wav(), self.humai)
        self.assertEqual([f for _, _, files in os.walk(self._media) for f in files], [])


class TranscriptReadTests(ConsultationTestCase):
    def test_version_zero_is_not_the_latest(self):
        """Avant : ?version=0 renvoyait la dernière version."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "end")
        self.assertEqual(self.client.get(self.url(cid, "transcript") + "?version=0").status_code, 404)
        self.assertEqual(self.client.get(self.url(cid, "transcript") + "?version=abc").status_code, 400)

    def test_reads_are_audited(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "end")
        self.client.get(self.url(cid, "transcript"))
        b"".join(self.client.get(self.url(cid, "recordings/1")).streaming_content)
        reads = AuditEvent.objects.filter(action__in=["consultation.transcript_read",
                                                      "consultation.recording_downloaded"])
        self.assertEqual({(e.action, e.actor_id) for e in reads},
                         {("consultation.transcript_read", self.humai.id),
                          ("consultation.recording_downloaded", self.humai.id)})

    def test_transcript_segments_point_back_to_the_audio(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.upload(cid)
        self.post(cid, "end")
        doc = self.client.get(self.url(cid, "transcript")).json()
        self.assertEqual(doc["schema_version"], 1)
        self.assertEqual([s["id"] for s in doc["segments"]], [0, 1, 2, 3])
        self.assertEqual([s["recording_part"] for s in doc["segments"]], [1, 1, 2, 2])


@override_settings(TRANSCRIPTION_MODE="celery", TRANSCRIPTION_MAX_RETRIES=2, TRANSCRIPTION_RETRY_DELAY_S=0)
class QueueFailureTests(ConsultationTestCase):
    def setUp(self):
        super().setUp()
        from config.celery import app

        self.app = app
        self._eager = (app.conf.task_always_eager, app.conf.task_eager_propagates)
        app.conf.task_always_eager, app.conf.task_eager_propagates = True, False
        self.as_user(self.humai)
        self.cid = self.create()
        self.post(self.cid, "start")
        self.upload(self.cid)

    def tearDown(self):
        self.app.conf.task_always_eager, self.app.conf.task_eager_propagates = self._eager
        super().tearDown()

    def test_broker_down_fails_cleanly_and_can_be_retried(self):
        """Avant : exception (500) et consultation bloquée pour toujours en « transcribing »."""
        with mock.patch("consultations.tasks.transcribe_consultation.delay",
                        side_effect=ConnectionError("redis arrêté")):
            r = self.post(self.cid, "end")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["status"], "transcription_failed")
        self.assertIn("injoignable", r.data["last_error"])
        self.assertEqual(self.post(self.cid, "transcribe").status_code, 202)
        self.assertEqual(self.client.get(self.url(self.cid)).data["status"], "transcribed")

    def test_permanent_error_is_not_retried(self):
        provider = mock.Mock()
        provider.transcribe.side_effect = PermanentTranscriptionError("Audio illisible")
        with mock.patch("consultations.tasks.get_provider", return_value=provider):
            r = self.post(self.cid, "end")
        self.assertEqual(provider.transcribe.call_count, 1)
        data = self.client.get(self.url(self.cid)).data
        self.assertEqual((data["status"], data["last_error"]), ("transcription_failed", "Audio illisible"))

    def test_redelivered_task_cannot_loop_forever(self):
        """Worker tué en pleine transcription : Celery rejoue la tâche (acks_late). Le compteur en base borne ça."""
        from consultations.tasks import run_transcription

        with mock.patch("consultations.tasks.enqueue_transcription"):  # la tâche « se perd »
            self.post(self.cid, "end")
        Consultation.objects.filter(pk=self.cid).update(transcription_attempts=3)  # 3 essais déjà consommés
        run_transcription(self.cid)
        c = Consultation.objects.get(pk=self.cid)
        self.assertEqual(c.status, "transcription_failed")
        self.assertIn("Abandon", c.last_error)


class StuckTranscriptionTests(ConsultationTestCase):
    def setUp(self):
        super().setUp()
        self.as_user(self.humai)
        self.cid = self.create()
        self.post(self.cid, "start")
        self.upload(self.cid)
        with mock.patch("consultations.tasks.enqueue_transcription"):  # la mise en file est perdue
            self.post(self.cid, "end")
        Consultation.objects.filter(pk=self.cid).update(
            transcription_queued_at=timezone.now() - timedelta(hours=3))

    def run_command(self, *args):
        out = io.StringIO()
        call_command("relancer_transcriptions", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_changes_nothing(self):
        out = self.run_command("--apres", "3600", "--essai-a-blanc")
        self.assertIn("remise en file", out)
        self.assertEqual(Consultation.objects.get(pk=self.cid).status, "transcribing")

    def test_stuck_transcription_is_requeued(self):
        out = self.run_command("--apres", "3600")
        self.assertIn("1 transcription(s)", out)
        self.assertEqual(Consultation.objects.get(pk=self.cid).status, "transcribed")

    def test_recent_one_is_left_alone(self):
        self.assertIn("0 transcription(s)", self.run_command("--apres", str(24 * 3600)))

    def test_exhausted_one_is_failed(self):
        Consultation.objects.filter(pk=self.cid).update(transcription_attempts=99)
        self.run_command("--apres", "3600")
        self.assertEqual(Consultation.objects.get(pk=self.cid).status, "transcription_failed")


class DeployChecksTests(ConsultationTestCase):
    def ids(self):
        return {m.id for m in run_checks(include_deployment_checks=True) if m.id.startswith("consultations.")}

    def test_dev_defaults_are_flagged(self):
        with override_settings(TRANSCRIPTION_MODE="sync", STT_PROVIDER="fake"):
            self.assertTrue({"consultations.W001", "consultations.W002"} <= self.ids())

    def test_production_settings_are_clean(self):
        with override_settings(TRANSCRIPTION_MODE="celery", STT_PROVIDER="faster-whisper", LIVEKIT_URL=""):
            self.assertEqual(self.ids(), set())


@unittest.skipUnless(connection.vendor == "postgresql", "verrous réels : PostgreSQL seulement (SQLite les ignore)")
class ConcurrencyTests(ConsultationTestCase):
    def test_simultaneous_uploads_get_distinct_parts(self):
        """Deux pistes qui arrivent en même temps (deux webhooks) : numéros de morceau distincts, rien de perdu."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        consultation = Consultation.objects.get(pk=cid)
        errors = []

        def upload(name):
            try:
                services.add_recording(consultation, silent_wav(name), self.humai)
            except Exception as exc:  # pragma: no cover - remonté par l'assertion
                errors.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=upload, args=(f"piste{i}.wav",)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        parts = sorted(Artifact.objects.filter(type="audio_recording").values_list("version", flat=True))
        self.assertEqual(parts, [1, 2, 3, 4])


class RetentionTests(ConsultationTestCase):
    def setUp(self):
        super().setUp()
        self.as_user(self.humai)
        self.cid = self.create()
        self.post(self.cid, "start")
        self.upload(self.cid)
        self.post(self.cid, "end")
        Consultation.objects.filter(pk=self.cid).update(ended_at=timezone.now() - timedelta(days=40))

    def run_command(self, *args):
        out = io.StringIO()
        call_command("purger_audio", *args, stdout=out)
        return out.getvalue()

    def test_disabled_by_default(self):
        self.assertIn("non fixée", self.run_command())
        self.assertEqual(Artifact.objects.filter(type="audio_recording").count(), 1)

    def test_old_audio_is_erased_transcript_is_kept(self):
        self.assertIn("1 enregistrement(s)", self.run_command("--jours", "30"))
        self.assertEqual(Artifact.objects.filter(type="audio_recording").count(), 0)
        self.assertEqual(Artifact.objects.filter(type="transcript").count(), 1)
        self.assertEqual(self.client.get(self.url(self.cid, "transcript")).status_code, 200)
        self.assertTrue(AuditEvent.objects.filter(action="consultation.audio_purged").exists())

    def test_recent_audio_is_kept(self):
        self.assertIn("0 enregistrement(s)", self.run_command("--jours", "60"))

    def test_failed_transcription_audio_is_also_erased(self):
        Consultation.objects.filter(pk=self.cid).update(status="transcription_failed")
        self.assertIn("1 enregistrement(s)", self.run_command("--jours", "30"))


class DownloadSafetyTests(ConsultationTestCase):
    def test_declared_content_type_is_never_served(self):
        """Un « audio » envoyé comme text/html ne doit pas être servi comme une page (XSS sur l'admin)."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        trap = SimpleUploadedFile("x.ogg", b"OggS<html><script>alert(1)</script></html>", content_type="text/html")
        self.assertEqual(self.upload(cid, trap).status_code, 201)
        r = self.client.get(self.url(cid, "recordings/1"))
        self.assertEqual(r["Content-Type"], "audio/ogg")
        self.assertTrue(r["Content-Disposition"].startswith("attachment"))
        self.assertEqual(self.client.get(self.url(cid, "recordings")).data[0]["content_type"], "audio/ogg")


class StuckThresholdTests(ConsultationTestCase):
    def test_a_running_attempt_is_not_taken_for_stuck(self):
        """Un essai qui démarre rafraîchit l'heure de référence : une longue série de relances n'est pas doublée."""
        from consultations.tasks import requeue_stuck

        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        with mock.patch("consultations.tasks.enqueue_transcription"):
            self.post(cid, "end")
        old = timezone.now() - timedelta(hours=5)
        Consultation.objects.filter(pk=cid).update(transcription_queued_at=old)
        with mock.patch("consultations.tasks.get_provider") as provider:  # essai en cours (simulé)
            provider.return_value.transcribe.side_effect = RuntimeError("encore en cours")
            from consultations.tasks import run_transcription

            with self.assertRaises(RuntimeError):
                run_transcription(cid, mark_failed=False)
        self.assertGreater(Consultation.objects.get(pk=cid).transcription_queued_at, old)
        self.assertEqual(requeue_stuck(3600, dry_run=True), [])
