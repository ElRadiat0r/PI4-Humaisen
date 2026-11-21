from unittest import mock

import jsonschema

from consultations.commun import Artifact, AuditEvent
from consultations.stt import Segment, TranscriptionError, TranscriptResult

from .helpers import ConsultationTestCase, load_schema, silent_wav


class HappyPathTests(ConsultationTestCase):
    def test_full_flow_produces_transcript_matching_contract(self):
        self.as_user(self.humai)
        cid = self.create()

        r = self.post(cid, "start")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["status"], "in_progress")
        self.assertTrue(r.data["recording_allowed"])
        self.assertEqual(r.data["join"]["room_name"], f"consultation-{cid}")

        r = self.upload(cid)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data["recordings_count"], 1)
        self.assertEqual(r.data["status"], "in_progress")  # pas de transcription pendant l'appel

        r = self.post(cid, "end")
        self.assertEqual(r.data["status"], "transcribed")
        self.assertEqual(r.data["transcript_version"], 1)

        r = self.client.get(self.url(cid, "transcript"))
        self.assertEqual(r.status_code, 200)
        doc = r.json()
        jsonschema.validate(doc, load_schema())
        self.assertEqual(doc["consultation_id"], cid)
        self.assertEqual(doc["project_id"], str(self.project.id))
        self.assertEqual(doc["appointment_id"], str(self.appointment.id))
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["stt_provider"], "fake")
        self.assertEqual(doc["full_text"], "Bonjour, j'ai une question sur mon bail. Bonjour, je vous écoute.")
        self.assertTrue(all(s["speaker"] == "unknown" for s in doc["segments"]))

        actions = list(AuditEvent.objects.values_list("action", flat=True))
        self.assertEqual(
            actions,
            ["consultation.created", "consultation.started", "consultation.recording_added",
             "consultation.ended", "consultation.transcription_requested", "consultation.transcribed",
             "consultation.transcript_read"],
        )

    def test_create_is_idempotent(self):
        self.as_user(self.client_user)
        r1 = self.client.post("/api/consultations/", {"appointment_id": str(self.appointment.id)}, format="json")
        r2 = self.client.post("/api/consultations/", {"appointment_id": str(self.appointment.id)}, format="json")
        self.assertEqual((r1.status_code, r2.status_code), (201, 200))
        self.assertEqual(r1.data["id"], r2.data["id"])

    def test_upload_after_end_transcribes_immediately(self):
        """Mode secours : l'appel est fini, on dépose le fichier ensuite."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        r = self.post(cid, "end")
        self.assertEqual(r.data["status"], "ended")  # consentement, mais pas encore d'audio
        r = self.upload(cid)
        self.assertEqual(r.data["status"], "transcribed")

    def test_two_parts_after_interruption_are_chained(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid, silent_wav("partie1.wav"))
        self.upload(cid, silent_wav("partie2.wav"))
        self.post(cid, "end")
        doc = self.client.get(self.url(cid, "transcript")).json()
        self.assertEqual(len(doc["segments"]), 4)
        self.assertEqual(doc["duration_s"], 19.6)
        self.assertEqual(doc["segments"][2]["start"], 9.8)  # 2e morceau décalé de la durée du 1er
        r = self.client.get(self.url(cid, "recordings"))
        self.assertEqual([p["part"] for p in r.data], [1, 2])

    def test_retranscription_creates_new_version_and_keeps_old(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "end")
        r = self.post(cid, "transcribe")
        self.assertEqual(r.status_code, 202)
        self.assertEqual(r.data["transcript_version"], 2)
        self.assertEqual(self.client.get(self.url(cid, "transcript")).json()["version"], 2)
        self.assertEqual(self.client.get(self.url(cid, "transcript") + "?version=1").json()["version"], 1)

    def test_recording_download(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        r = self.client.get(self.url(cid, "recordings/1"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(b"".join(r.streaming_content).startswith(b"RIFF"))

    def test_rejects_non_audio_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        r = self.upload(cid, SimpleUploadedFile("note.txt", b"hello", content_type="text/plain"))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "invalid_recording")

    def test_invalid_transition_returns_409(self):
        self.as_user(self.humai)
        cid = self.create()
        r = self.post(cid, "end")  # pas démarrée
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.data["code"], "invalid_transition")

    def test_upload_before_start_is_refused(self):
        self.as_user(self.humai)
        cid = self.create()
        r = self.upload(cid)
        self.assertEqual(r.status_code, 403)  # recording_allowed n'est fixé qu'au démarrage


class FailureTests(ConsultationTestCase):
    def test_failure_then_retry(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)

        broken = mock.Mock()
        broken.transcribe.side_effect = TranscriptionError("modèle indisponible")
        with mock.patch("consultations.tasks.get_provider", return_value=broken):
            r = self.post(cid, "end")
        self.assertEqual(r.data["status"], "transcription_failed")
        self.assertIn("modèle indisponible", r.data["last_error"])
        self.assertEqual(self.client.get(self.url(cid, "transcript")).status_code, 404)

        r = self.post(cid, "transcribe")
        self.assertEqual(r.data["status"], "transcribed")
        self.assertEqual(r.data["transcript_version"], 1)
        self.assertEqual(r.data["last_error"], "")

    def test_transcription_task_is_idempotent(self):
        from consultations.tasks import run_transcription

        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "end")
        run_transcription(cid)  # deuxième exécution : ne doit rien produire
        self.assertEqual(Artifact.objects.filter(type="transcript").count(), 1)

    def test_language_comes_from_provider(self):
        provider = mock.Mock()
        provider.transcribe.return_value = TranscriptResult(
            language="en", duration_s=2.0, segments=[Segment(0.0, 2.0, "Hello")], provider="stub", model="m"
        )
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        with mock.patch("consultations.tasks.get_provider", return_value=provider):
            self.post(cid, "end")
        doc = self.client.get(self.url(cid, "transcript")).json()
        self.assertEqual((doc["language"], doc["stt_provider"], doc["full_text"]), ("en", "stub", "Hello"))


class NoConsentTests(ConsultationTestCase):
    consent = False

    def test_call_possible_but_no_recording_no_transcript(self):
        self.as_user(self.humai)
        cid = self.create()
        r = self.post(cid, "start")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.data["recording_allowed"])

        r = self.upload(cid)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.data["code"], "recording_not_allowed")

        r = self.post(cid, "end")
        self.assertEqual(r.data["status"], "closed_no_recording")

        self.assertEqual(self.client.get(self.url(cid, "transcript")).status_code, 404)
        r = self.post(cid, "transcribe")
        self.assertEqual((r.status_code, r.data["code"]), (403, "recording_not_allowed"))
        self.assertEqual(Artifact.objects.count(), 0)

    def test_consent_withdrawn_before_resume_blocks_recording(self):
        self.project.recording_consent = True
        self.project.save()
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.project.recording_consent = False
        self.project.save()
        from consultations.models import Consultation

        Consultation.objects.filter(pk=cid).update(status="interrupted")
        self.post(cid, "start")  # reprise
        self.assertEqual(self.upload(cid).status_code, 403)


class PermissionTests(ConsultationTestCase):
    def setUp(self):
        super().setUp()
        self.as_user(self.humai)
        self.cid = self.create()
        self.post(self.cid, "start")
        self.upload(self.cid)
        self.post(self.cid, "end")

    def test_stranger_sees_nothing(self):
        self.as_user(self.stranger)
        for action in ["", "transcript", "recordings", "recordings/1"]:
            with self.subTest(action=action):
                self.assertEqual(self.client.get(self.url(self.cid, action)).status_code, 404)
        self.assertEqual(self.post(self.cid, "transcribe").status_code, 404)
        r = self.client.post("/api/consultations/", {"appointment_id": str(self.appointment.id)}, format="json")
        self.assertEqual(r.status_code, 404)

    def test_humai_and_admin_can_read_raw_data(self):
        for user in [self.humai, self.admin]:
            with self.subTest(user=user.username):
                self.as_user(user)
                for action in ["transcript", "recordings", "recordings/1"]:
                    self.assertEqual(self.client.get(self.url(self.cid, action)).status_code, 200, action)

    def test_client_sees_state_but_not_raw_data(self):
        """Règle du partenaire : rien au client sans validation humaine. Il lira le CR publié (P3a)."""
        self.as_user(self.client_user)
        r = self.client.get(self.url(self.cid))
        self.assertEqual((r.status_code, r.data["my_role"]), (200, "client"))
        for action in ["transcript", "recordings", "recordings/1"]:
            with self.subTest(action=action):
                r = self.client.get(self.url(self.cid, action))
                self.assertEqual((r.status_code, r.data["code"]), (403, "role_not_allowed"))

    def test_client_cannot_drive_the_call(self):
        self.as_user(self.client_user)
        for action in ["start", "interrupt", "end", "transcribe"]:
            with self.subTest(action=action):
                self.assertEqual(self.post(self.cid, action).status_code, 403)
        self.assertEqual(self.upload(self.cid).status_code, 403)
        self.assertEqual(self.client.get(self.url(self.cid)).data["transcript_version"], 1)  # rien relancé

    def test_anonymous_is_rejected(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(self.url(self.cid, "transcript")).status_code, (401, 403))
