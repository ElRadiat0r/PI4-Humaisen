"""Défauts trouvés par l'audit du 2026-11-21 (sécurité, logique, qualité des tests) : un test par défaut corrigé."""

import os
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.files.storage import FileSystemStorage
from django.core.management import call_command
from django.utils import timezone
from livekit import api

from consultations import services
from consultations.commun import Appointment, Artifact, AuditEvent, Project
from consultations.livekit import LiveKitUnavailable
from consultations.models import Consultation, LiveKitEgress
from consultations.stt import PermanentTranscriptionError
from consultations.stt.faster_whisper_provider import FasterWhisperProvider

from .helpers import ConsultationTestCase
from .test_livekit import T0, LiveKitTestCase


def age(cid, **delta):
    """Fait comme si le dernier changement d'état de la consultation datait d'il y a `delta`."""
    Consultation.objects.filter(pk=cid).update(status_changed_at=timezone.now() - timedelta(**delta))


# --- Lot 1 ------------------------------------------------------------------------------------------------------


class MicrophoneOnlyTests(LiveKitTestCase):
    def test_token_allows_the_microphone_only(self):
        cid, _ = self.started_call()
        verifier = api.TokenVerifier("devkey", "secret-de-test-assez-long-0123456789")
        for user in (self.client_user, self.humai):
            with self.subTest(user.username):
                self.as_user(user)
                claims = verifier.verify(self.post(cid, "join").data["token"])
                self.assertEqual(claims.video.can_publish_sources, ["microphone"])

    def test_video_track_is_never_stored_as_audio(self):
        """Caméra ou partage d'écran enregistré quand même (ancien jeton, client modifié) : piste ignorée et effacée,
        la transcription se fait avec les pistes audio."""
        cid, room = self.started_call()
        humai, client = f"humai-{self.humai.pk}", f"client-{self.client_user.pk}"
        self.webhook("egress_ended", "EV_1", egress_info=self.egress(room, "EG_H", humai, "EGRESS_COMPLETE"))
        self.webhook("egress_ended", "EV_2",
                     egress_info=self.egress(room, "EG_V", client, "EGRESS_COMPLETE", ext=".webm"))
        data = self.post(cid, "end").data
        self.assertEqual((data["status"], data["recordings_count"]), ("transcribed", 1))
        video = LiveKitEgress.objects.get(egress_id="EG_V")
        self.assertEqual(video.ingest_state, "skipped")
        self.assertIn("non audio", video.error)
        self.assertEqual(self.source_files(), [])


class VideoOnlyFileTests(ConsultationTestCase):
    def test_file_without_audio_stream_is_a_permanent_error(self):
        """Vérifié avec le vrai faster-whisper : un .webm sans piste audio lève IndexError. Plus de relances inutiles."""
        provider = FasterWhisperProvider()
        provider._whisper = mock.Mock()
        provider._whisper.transcribe.side_effect = IndexError("tuple index out of range")
        with self.assertRaisesMessage(PermanentTranscriptionError, "Aucune piste audio"):
            provider.transcribe("video.webm")


class AbandonedCallTests(ConsultationTestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command("terminer_appels_abandonnes", *args, stdout=out)
        return out.getvalue()

    def interrupted_call_with_audio(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "interrupt")
        return cid

    def test_interruption_never_resumed_is_ended_and_transcribed(self):
        """Avant : les participants fermaient l'onglet, la consultation restait « interrompue » pour toujours."""
        cid = self.interrupted_call_with_audio()
        age(cid, minutes=31)
        self.assertIn("1 appel(s) terminé(s)", self.run_command())
        c = Consultation.objects.get(pk=cid)
        self.assertEqual(c.status, "transcribed")
        self.assertIsNotNone(c.ended_at)
        event = AuditEvent.objects.get(action="consultation.ended")
        self.assertEqual((event.actor, event.data["reason"]), (None, "abandoned_after_interruption"))

    def test_recent_interruption_is_left_alone(self):
        cid = self.interrupted_call_with_audio()
        age(cid, minutes=10)
        self.run_command()
        self.assertEqual(Consultation.objects.get(pk=cid).status, "interrupted")

    def test_call_in_progress_for_too_long_is_ended(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        age(cid, hours=7)
        self.run_command()
        self.assertEqual(Consultation.objects.get(pk=cid).status, "ended")

    def test_dry_run_changes_nothing(self):
        cid = self.interrupted_call_with_audio()
        age(cid, hours=1)
        self.assertIn("essai à blanc", self.run_command("--essai-a-blanc"))
        self.assertEqual(Consultation.objects.get(pk=cid).status, "interrupted")

    def test_call_resumed_in_between_is_not_ended(self):
        """Repris entre la recherche et le verrou : on ne coupe pas un appel actif."""
        cid = self.interrupted_call_with_audio()
        limit = timezone.now() - timedelta(minutes=30)
        self.post(cid, "start")  # reprise juste avant le passage de la commande
        services.end_consultation(cid, None, reason="abandoned_after_interruption", unchanged_before=limit)
        self.assertEqual(Consultation.objects.get(pk=cid).status, "in_progress")


class AbandonedLiveKitCallTests(LiveKitTestCase):
    def test_everyone_left_then_nobody_ended_the_call(self):
        cid, room = self.started_call()
        self.webhook("egress_ended", "EV_1",
                     egress_info=self.egress(room, "EG_H", f"humai-{self.humai.pk}", "EGRESS_COMPLETE"))
        self.everyone_leaves(room)
        self.assertEqual(Consultation.objects.get(pk=cid).status, "interrupted")
        age(cid, hours=1)
        call_command("terminer_appels_abandonnes", stdout=StringIO())
        self.assertEqual(Consultation.objects.get(pk=cid).status, "transcribed")
        self.assertIn(room, self.lk.deleted)


class ConsentReadTests(ConsultationTestCase):
    def transcribed_call(self, appointment=None):
        self.as_user(self.humai)
        r = self.client.post("/api/consultations/", {"appointment_id": str((appointment or self.appointment).id)},
                             format="json")
        cid = r.data["id"]
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "end")
        return cid

    def files_on_disk(self):
        return [f for _, _, files in os.walk(self._media) for f in files]

    def test_withdrawal_without_notification_is_applied_before_reading(self):
        """Avant : consentement retiré sans appel du module (mise à jour directe) → transcript et audio lisibles."""
        cid = self.transcribed_call()
        Project.objects.filter(pk=self.project.pk).update(recording_consent=False)  # aucun signal
        r = self.client.get(self.url(cid, "transcript"))
        self.assertEqual((r.status_code, r.data["code"]), (404, "no_transcript"))
        self.assertEqual(self.client.get(self.url(cid, "recordings/1")).status_code, 404)
        self.assertEqual(self.client.get(self.url(cid)).data["status"], "closed_no_recording")
        self.assertEqual(Artifact.objects.count(), 0)
        self.assertEqual(self.files_on_disk(), [])

    def test_unticking_consent_in_the_admin_erases_everything(self):
        cid = self.transcribed_call()
        root = type(self.admin).objects.create_superuser("racine", password=None)
        self.client.force_login(root)
        r = self.client.post(f"/admin/commun_provisoire/project/{self.project.pk}/change/", {
            "owner": self.client_user.pk, "problem_statement": "Question fictive", "domain": "", "status": "open",
        })  # case « recording_consent » décochée
        self.assertEqual(r.status_code, 302, r.content[:500])
        self.assertEqual(Consultation.objects.get(pk=cid).status, "closed_no_recording")
        self.assertEqual(Artifact.objects.count(), 0)
        self.assertEqual(self.files_on_disk(), [])

    def test_one_undeletable_file_does_not_stop_the_withdrawal(self):
        """Avant : un fichier ouvert ailleurs (Windows) interrompait le retrait ; les consultations suivantes du
        dossier gardaient leur audio."""
        first = self.transcribed_call()
        second = self.transcribed_call(Appointment.objects.create(project=self.project, expert=self.humai))
        real_delete = FileSystemStorage.delete
        calls = []

        def flaky_delete(storage, name):
            calls.append(name)
            if len(calls) == 1:
                raise PermissionError("fichier ouvert par un autre programme")
            return real_delete(storage, name)

        with mock.patch.object(FileSystemStorage, "delete", flaky_delete), self.assertLogs(
                "consultations.services", "ERROR"):
            self.project.recording_consent = False
            self.project.save()
        statuses = set(Consultation.objects.filter(pk__in=[first, second]).values_list("status", flat=True))
        self.assertEqual(statuses, {"closed_no_recording"})
        self.assertEqual(Artifact.objects.count(), 0)
        self.assertEqual(len(self.files_on_disk()), 1)  # seul le fichier verrouillé reste (signalé dans les logs)


class LiveKitDownDuringGraceTests(LiveKitTestCase):
    def call_with_a_missing_track(self):
        cid, room = self.started_call()
        self.webhook("egress_ended", "EV_1", egress_info=self.egress(
            room, "EG_C", f"client-{self.client_user.pk}", "EGRESS_COMPLETE"))
        self.webhook("egress_started", "EV_2", egress_info=self.egress(room, "EG_H", f"humai-{self.humai.pk}"))
        self.lk.list_egress = mock.Mock(side_effect=LiveKitUnavailable("arrêté"))
        self.assertEqual(self.post(cid, "end").data["status"], "ended")
        return cid

    def test_transcription_starts_after_grace_even_if_livekit_stays_down(self):
        """Avant : la réconciliation abandonnait dès que LiveKit ne répondait pas, la consultation restait « ended »."""
        cid = self.call_with_a_missing_track()
        Consultation.objects.filter(pk=cid).update(ended_at=timezone.now() - timedelta(minutes=20))
        call_command("synchroniser_livekit", stdout=StringIO())
        c = Consultation.objects.get(pk=cid)
        self.assertEqual((c.status, services.recordings_of(c).count()), ("transcribed", 1))

    def test_still_handled_long_after_the_grace_period(self):
        cid = self.call_with_a_missing_track()
        Consultation.objects.filter(pk=cid).update(ended_at=timezone.now() - timedelta(hours=5))
        self.lk.list_egress.reset_mock()
        call_command("synchroniser_livekit", stdout=StringIO())
        self.assertEqual(Consultation.objects.get(pk=cid).status, "transcribed")
        self.lk.list_egress.assert_not_called()  # au-delà de 2 délais de grâce, LiveKit n'est plus interrogé


# --- Lot 2 ------------------------------------------------------------------------------------------------------


class ConsentRaceTests(LiveKitTestCase):
    def test_withdrawal_while_the_room_is_being_created_stops_the_recording(self):
        """Avant : retrait validé pendant /start/ → salle recréée AVEC enregistrement, tout l'appel enregistré."""
        real_create = self.lk.create_room
        raced = []

        def create_while_consent_is_withdrawn(name, egress_filepath=None):
            if egress_filepath and not raced:  # le retrait est validé juste avant que la salle soit créée
                raced.append(True)
                Project.objects.filter(pk=self.project.pk).update(recording_consent=False)
                services.on_consent_withdrawn(self.project)
            real_create(name, egress_filepath)

        self.lk.create_room = create_while_consent_is_withdrawn
        cid, room = self.started_call()
        self.assertTrue(raced)
        self.assertIsNone(self.lk.rooms.get(room))  # aucune salle qui enregistre ne reste ouverte
        r = self.post(cid, "join")
        self.assertFalse(r.data["recording"])
        self.assertIsNone(self.lk.rooms[room])

    def test_withdrawal_while_livekit_is_down_is_retried(self):
        """Avant : l'échec était seulement journalisé ; la salle continuait d'enregistrer."""
        cid, room = self.started_call()
        self.lk.down = True
        self.project.recording_consent = False
        self.project.save()
        self.assertTrue(Consultation.objects.get(pk=cid).livekit_stop_pending)
        self.assertEqual(self.post(cid, "join").status_code, 503)  # personne n'entre dans une salle qui enregistre
        self.lk.down = False
        call_command("synchroniser_livekit", stdout=StringIO())
        self.assertFalse(Consultation.objects.get(pk=cid).livekit_stop_pending)
        self.assertIn(room, self.lk.deleted)
        r = self.post(cid, "join")
        self.assertEqual((r.status_code, r.data["recording"]), (200, False))

    def test_consent_given_during_interruption_records_after_resume(self):
        """Avant : /join/ annonçait « enregistrement » alors que la salle, déjà ouverte, n'enregistrait pas."""
        self.project.recording_consent = False
        self.project.save()
        cid, room = self.started_call()
        self.assertIsNone(self.lk.rooms[room])
        self.post(cid, "interrupt")
        self.project.recording_consent = True
        self.project.save()
        self.post(cid, "start")
        self.assertIsNotNone(self.lk.rooms[room])  # salle remplacée par une salle qui enregistre
        self.assertTrue(self.post(cid, "join").data["recording"])


class FailedTrackTests(LiveKitTestCase):
    def finished(self, room, egress_id, status):
        info = self.egress(room, egress_id, f"humai-{self.humai.pk}", "EGRESS_COMPLETE")  # écrit le fichier
        info.status = api.EgressStatus.Value(status)
        return info

    def test_track_stopped_by_the_duration_limit_is_kept(self):
        """Avant : une piste arrêtée par la limite de LiveKit était perdue (et restait sur le disque)."""
        cid, room = self.started_call()
        self.webhook("egress_ended", "EV_1", egress_info=self.finished(room, "EG_L", "EGRESS_LIMIT_REACHED"))
        data = self.post(cid, "end").data
        self.assertEqual((data["status"], data["recordings_count"]), ("transcribed", 1))
        self.assertEqual(self.source_files(), [])

    def test_failed_track_partial_file_is_deleted(self):
        cid, room = self.started_call()
        self.webhook("egress_ended", "EV_1", egress_info=self.finished(room, "EG_F", "EGRESS_FAILED"))
        egress = LiveKitEgress.objects.get(egress_id="EG_F")
        self.assertEqual(egress.ingest_state, "skipped")
        self.assertIn("fichier partiel effacé", egress.error)
        self.assertEqual(self.source_files(), [])


class OrphanSweepTests(LiveKitTestCase):
    def write(self, folder, old=True):
        path = os.path.join(self.recordings_dir, folder, "piste.ogg")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"OggS")
        if old:
            stamp = (timezone.now() - timedelta(days=1)).timestamp()
            os.utime(path, (stamp, stamp))
        return path

    def test_files_nobody_waits_for_are_removed(self):
        cid, room = self.started_call()
        live = self.write(room)  # appel en cours : on garde
        unknown = self.write("salle-inconnue")
        recent = self.write("salle-inconnue-recente", old=False)  # peut-être en cours d'écriture : on garde
        call_command("synchroniser_livekit", stdout=StringIO())
        self.assertTrue(os.path.exists(live))
        self.assertFalse(os.path.exists(unknown))
        self.assertTrue(os.path.exists(recent))
        self.post(cid, "end")
        Consultation.objects.filter(pk=cid).update(status="closed_no_recording")  # plus rien n'attend ce dossier
        self.write(room)
        call_command("synchroniser_livekit", stdout=StringIO())
        self.assertFalse(os.path.exists(os.path.join(self.recordings_dir, room)))


class RoomFinishedTests(LiveKitTestCase):
    def test_late_notification_from_a_replaced_room_is_ignored(self):
        """Avant : la fermeture (en retard) d'une ancienne salle remettait l'appel repris en « interrompu »."""
        cid, room = self.started_call()
        self.webhook("participant_joined", "EV_1", room=room)
        self.assertIn(room, self.lk.rooms)  # la salle actuelle existe
        self.webhook("room_finished", "EV_2", room=room)
        self.assertEqual(Consultation.objects.get(pk=cid).status, "in_progress")

    def test_room_closed_because_nobody_came_keeps_the_call_open(self):
        """Salle fermée par LiveKit faute de participants (5 min) : le client qui arrive en retard peut entrer."""
        cid, room = self.started_call()
        self.lk.rooms.pop(room)
        self.webhook("room_finished", "EV_1", room=room)
        self.assertEqual(Consultation.objects.get(pk=cid).status, "in_progress")
        self.as_user(self.client_user)
        self.assertEqual(self.post(cid, "join").status_code, 200)
        self.assertIn(room, self.lk.rooms)  # recréée


class UploadLimitTests(ConsultationTestCase):
    def test_oversized_upload_is_refused_before_reading_it(self):
        """Avant : le corps entier était reçu (et écrit sur disque) avant tout contrôle, même pour un inconnu."""
        from django.core.files.uploadedfile import SimpleUploadedFile

        from consultations.uploads import MULTIPART_MARGIN

        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        big = SimpleUploadedFile("gros.wav", b"RIFF" + b"\x00" * (MULTIPART_MARGIN + 2000))
        with self.settings(RECORDING_MAX_BYTES=1000):
            self.as_user(self.stranger)
            r = self.post(cid, "recording", data={"file": big}, format="multipart")
        self.assertEqual((r.status_code, r.json()["code"]), (413, "invalid_recording"))

    def test_receiving_more_than_announced_is_cut(self):
        from django.core.files.uploadhandler import StopUpload

        from consultations.uploads import MaxSizeUploadHandler

        handler = MaxSizeUploadHandler(request=mock.Mock())
        with self.settings(RECORDING_MAX_BYTES=10):
            self.assertEqual(handler.receive_data_chunk(b"12345", 0), b"12345")
            with self.assertRaises(StopUpload):
                handler.receive_data_chunk(b"123456", 5)

    def test_number_of_uploaded_parts_is_limited(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        with self.settings(RECORDING_MAX_PARTS=2):
            self.assertEqual(self.upload(cid).status_code, 201)
            self.assertEqual(self.upload(cid).status_code, 201)
            r = self.upload(cid)
        self.assertEqual((r.status_code, r.data["code"]), (400, "invalid_recording"))


# --- Lot 3 ------------------------------------------------------------------------------------------------------


class SmallFixesTests(ConsultationTestCase):
    def started(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        return cid

    def test_client_never_sees_the_technical_error(self):
        """Avant : le client lisait l'erreur brute (chemin du serveur, identifiants)."""
        cid = self.started()
        self.upload(cid)
        failing = mock.Mock()
        failing.transcribe.side_effect = PermanentTranscriptionError("Audio illisible : /srv/media/projects/x.wav")
        with mock.patch("consultations.tasks.get_provider", return_value=failing):
            self.assertEqual(self.post(cid, "end").data["status"], "transcription_failed")
        self.assertIn("/srv/media", self.client.get(self.url(cid)).data["last_error"])  # le HumAI la voit
        self.as_user(self.client_user)
        data = self.client.get(self.url(cid)).data
        self.assertEqual((data["status"], data["last_error"]), ("transcription_failed", ""))

    def test_non_ascii_digit_version_is_a_bad_request(self):
        """Avant : ?version=² faisait une erreur 500."""
        cid = self.started()
        self.upload(cid)
        self.post(cid, "end")
        self.assertEqual(self.client.get(self.url(cid, "transcript"), {"version": "²"}).status_code, 400)

    def test_transcript_date_is_really_utc(self):
        from datetime import UTC, datetime
        from zoneinfo import ZoneInfo

        from consultations.stt import Segment, TranscriptResult
        from consultations.transcript import build_transcript_document

        cid = self.started()
        c = Consultation.objects.get(pk=cid)
        part = mock.Mock(version=1, provenance={})
        result = TranscriptResult(language="fr", duration_s=1.0, segments=[Segment(0.0, 1.0, "Bonjour")],
                                  provider="fake", model="fake")
        paris = datetime(2026, 11, 20, 23, 15, tzinfo=UTC).astimezone(ZoneInfo("Europe/Paris"))
        doc = build_transcript_document(c, 1, [(part, result)], paris)
        self.assertEqual(doc["created_at"], "2026-11-20T23:15:00Z")

    def test_audio_signatures_are_checked_by_content(self):
        """Extension audio acceptée mais contenu refusé : RIFF qui n'est pas du WAVE (AVI), faux MP3, taille."""
        from django.core.files.uploadedfile import SimpleUploadedFile

        cid = self.started()
        for name, content in [("faux.wav", b"RIFF\x00\x00\x00\x00AVI " + b"\x00" * 100),
                              ("faux.mp3", b"\xff\x00" + b"\x00" * 100)]:
            with self.subTest(name):
                r = self.upload(cid, SimpleUploadedFile(name, content))
                self.assertEqual((r.status_code, r.data["code"]), (400, "invalid_recording"))
        with self.settings(RECORDING_MAX_BYTES=10), self.assertRaisesMessage(services.InvalidRecording, "volumineux"):
            services._check_audio_file(SimpleUploadedFile("long.wav", b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 20))
        self.assertEqual(Artifact.objects.count(), 0)

    def test_admin_and_double_role(self):
        """L'admin crée la consultation d'un rendez-vous qui n'est pas le sien ; un HumAI qui est aussi le client
        (cas de test) est traité en HumAI."""
        self.as_user(self.admin)
        r = self.client.post("/api/consultations/", {"appointment_id": str(self.appointment.id)}, format="json")
        self.assertEqual((r.status_code, r.data["my_role"]), (201, "admin"))
        own = Appointment.objects.create(project=self.project, expert=self.client_user)
        self.as_user(self.client_user)
        r = self.client.post("/api/consultations/", {"appointment_id": str(own.id)}, format="json")
        self.assertEqual(r.data["my_role"], "humai")


class TranscriptionRaceTests(ConsultationTestCase):
    def queued(self):
        """Consultation terminée, transcription demandée mais pas encore commencée par le worker."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        with self.settings(TRANSCRIPTION_MODE="celery"), mock.patch("consultations.tasks._send_to_celery"):
            self.upload(cid)
            self.post(cid, "end")
        self.assertEqual(Consultation.objects.get(pk=cid).status, "transcribing")
        return cid

    def test_consent_withdrawn_before_the_worker_starts(self):
        """Le moteur n'est même pas appelé : l'audio n'est pas traité après le retrait."""
        from consultations import tasks

        cid = self.queued()
        Project.objects.filter(pk=self.project.pk).update(recording_consent=False)  # sans signal
        engine = mock.Mock()
        with mock.patch("consultations.tasks.get_provider", return_value=engine):
            tasks.run_transcription(cid)
        engine.transcribe.assert_not_called()
        self.assertEqual(Consultation.objects.get(pk=cid).status, "closed_no_recording")

    def test_other_run_finishing_first_keeps_a_single_transcript(self):
        from consultations import tasks
        from consultations.stt.fake import FakeTranscriptionProvider

        cid = self.queued()
        real = FakeTranscriptionProvider()

        def meanwhile(path, language=None):
            tasks.run_transcription(cid)  # une autre exécution (tâche rejouée) passe et termine avant
            return real.transcribe(path, language)

        engine = mock.Mock()
        engine.transcribe.side_effect = meanwhile
        with mock.patch("consultations.tasks.get_provider", side_effect=[engine, real]):
            tasks.run_transcription(cid)
        self.assertEqual(services.transcripts_of(Consultation.objects.get(pk=cid)).count(), 1)
        self.assertEqual(Consultation.objects.get(pk=cid).transcript_version, 1)

    def test_storage_failure_when_saving_does_not_leave_it_stuck(self):
        """Avant : une erreur à l'écriture du transcript laissait la consultation « en cours » ~74 min."""
        from consultations import tasks

        cid = self.queued()
        with mock.patch("consultations.services.save_transcript", side_effect=OSError("disque plein")):
            tasks.run_transcription(cid)
        c = Consultation.objects.get(pk=cid)
        self.assertEqual(c.status, "transcription_failed")
        self.assertIn("disque plein", c.last_error)


class RetentionOnDiskTests(ConsultationTestCase):
    def test_purge_removes_files_and_dry_run_keeps_them(self):
        """Avant : seules les lignes en base étaient vérifiées, jamais les fichiers (exigence RGPD)."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.upload(cid)
        self.post(cid, "end")
        Consultation.objects.filter(pk=cid).update(ended_at=timezone.now() - timedelta(days=40))
        audio = [f for _, _, files in os.walk(self._media) for f in files if f.endswith(".wav")]
        self.assertEqual(len(audio), 1)

        call_command("purger_audio", "--jours", "30", "--essai-a-blanc", stdout=StringIO())
        self.assertEqual(services.recordings_of(Consultation.objects.get(pk=cid)).count(), 1)
        self.assertEqual(len([f for _, _, fs in os.walk(self._media) for f in fs if f.endswith(".wav")]), 1)

        call_command("purger_audio", "--jours", "30", stdout=StringIO())
        files = [f for _, _, fs in os.walk(self._media) for f in fs]
        self.assertFalse(any(f.endswith(".wav") for f in files))
        self.assertTrue(any(f.endswith(".json") for f in files))  # le transcript reste (il sert au CR)


class LiveKitSmallFixesTests(LiveKitTestCase):
    def test_undecodable_webhook_body_is_a_bad_request(self):
        """Avant : erreur 500 (avec la trace complète en DEBUG) pour un corps qui n'est pas de l'UTF-8."""
        r = self.client.generic("POST", "/api/webhooks/livekit/", b"\xff\xfe\x00", content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_egress_id_cannot_be_a_path(self):
        """Avant : egress_id « ../../x » servait à construire le chemin d'un fichier effacé."""
        _, room = self.started_call()
        info = self.egress(room, "EG_1", f"humai-{self.humai.pk}", "EGRESS_COMPLETE")
        info.egress_id = "../../x"
        self.assertEqual(self.webhook("egress_ended", "EV_1", egress_info=info).json()["result"], "ignored")
        self.assertEqual(LiveKitEgress.objects.count(), 0)

    def test_file_of_another_room_is_never_taken(self):
        """Avant : un enregistrement de la salle A pointant vers un fichier de la salle B le rangeait dans A et
        l'effaçait chez B."""
        _, room = self.started_call()
        other = os.path.join(self.recordings_dir, "consultation-autre", "piste.ogg")
        os.makedirs(os.path.dirname(other))
        with open(other, "wb") as f:
            f.write(b"OggS" + b"\x00" * 50)
        info = self.egress(room, "EG_1", f"humai-{self.humai.pk}", "EGRESS_COMPLETE", write_file=False)
        info.file_results[0].location = "/out/consultation-autre/piste.ogg"
        self.webhook("egress_ended", "EV_1", egress_info=info)
        self.assertEqual(Artifact.objects.count(), 0)
        self.assertTrue(os.path.exists(other))

    def test_path_escaping_the_room_folder_is_refused_even_if_the_file_exists(self):
        """Avant, ce test passait par hasard : le fichier visé n'existait pas. Ici il existe vraiment."""
        from consultations.livekit import local_file_for

        _, room = self.started_call()
        outside = os.path.join(os.path.dirname(self.recordings_dir), f"hors-{os.path.basename(self.recordings_dir)}")
        with open(outside, "wb") as f:
            f.write(b"OggS")
        self.addCleanup(os.remove, outside)
        escape = f"/out/{room}/../../{os.path.basename(outside)}"
        self.assertIsNone(local_file_for(escape, room))
        self.assertIsNone(local_file_for("", room))
        self.assertIsNone(local_file_for("/autre/piste.ogg", room))
        self.assertIsNone(local_file_for(f"/out/{room}", room))
        inside = local_file_for(f"/out/{room}/piste.ogg", room)
        self.assertEqual(inside, os.path.realpath(os.path.join(self.recordings_dir, room, "piste.ogg")))

    def test_refusal_reason_survives_a_later_notification(self):
        cid, room = self.started_call()
        info = self.egress(room, "EG_1", f"humai-{self.humai.pk}", "EGRESS_COMPLETE", write_file=False)
        self.webhook("egress_ended", "EV_1", egress_info=info)
        self.lk.egresses = [info]
        self.post(cid, "end")  # la réconciliation relit la même piste, sans erreur côté LiveKit
        self.assertIn("introuvable", LiveKitEgress.objects.get().error)

    def test_track_received_by_webhook_then_reconciled_is_stored_once(self):
        cid, room = self.started_call()
        info = self.egress(room, "EG_1", f"humai-{self.humai.pk}", "EGRESS_COMPLETE")
        self.webhook("egress_ended", "EV_1", egress_info=info)
        self.lk.egresses = [info]  # LiveKit renvoie la même piste à la réconciliation de /end/
        data = self.post(cid, "end").data
        self.assertEqual((data["status"], data["recordings_count"]), ("transcribed", 1))
        self.assertEqual(LiveKitEgress.objects.get().ingest_state, "ingested")

    def test_tracks_finishing_out_of_order_keep_the_real_timeline(self):
        """La piste du client (morceau 1) finit d'abord mais a commencé 3 s après celle du HumAI (morceau 2)."""
        cid, room = self.started_call()
        later = T0.replace(second=3)
        self.webhook("egress_ended", "EV_1", egress_info=self.egress(
            room, "EG_C", f"client-{self.client_user.pk}", "EGRESS_COMPLETE", started=later))
        self.webhook("egress_ended", "EV_2", egress_info=self.egress(
            room, "EG_H", f"humai-{self.humai.pk}", "EGRESS_COMPLETE", started=T0))
        self.post(cid, "end")
        segments = self.client.get(self.url(cid, "transcript")).json()["segments"]
        self.assertEqual([(s["speaker"], s["start"], s["recording_part"]) for s in segments][:2],
                         [("humai", 0.0, 2), ("client", 3.0, 1)])
        self.assertTrue(all(s["start"] >= 0 for s in segments))

    def test_livekit_down_at_end_still_ends_the_call(self):
        cid, _ = self.started_call()
        self.lk.down = True
        r = self.post(cid, "end")
        self.assertEqual((r.status_code, r.data["status"]), (200, "ended"))

    def test_dev_secret_is_flagged_for_production(self):
        from django.core.checks import run_checks

        from consultations.checks import DEV_LIVEKIT_SECRET

        with self.settings(LIVEKIT_API_SECRET=DEV_LIVEKIT_SECRET):
            ids = {m.id for m in run_checks(include_deployment_checks=True)}
        self.assertIn("consultations.W004", ids)


# --- Relecture des 3 lots (2026-11-21) : défauts introduits puis corrigés, mutants survivants -----------------------


class ReviewOfFixesTests(LiveKitTestCase):
    def test_recreation_is_not_lost_if_livekit_blinks_at_resume(self):
        """Consentement donné pendant la coupure, LiveKit en panne au /start/ : le /join/ suivant remplace quand même
        la salle (avant : la salle sans enregistrement restait, alors que /join/ annonçait « enregistrement »)."""
        self.project.recording_consent = False
        self.project.save()
        cid, room = self.started_call()
        self.post(cid, "interrupt")
        self.project.recording_consent = True
        self.project.save()
        self.lk.down = True
        self.post(cid, "start")
        self.lk.down = False
        r = self.post(cid, "join")
        self.assertTrue(r.data["recording"])
        self.assertIsNotNone(self.lk.rooms[room])

    def test_failed_stop_after_a_race_blocks_the_room(self):
        """Retrait pendant la création de la salle ET arrêt impossible : personne n'entre, arrêt refait plus tard."""
        real_create = self.lk.create_room

        def create_then_withdraw(name, egress_filepath=None):
            room = real_create(name, egress_filepath)
            if egress_filepath:
                Project.objects.filter(pk=self.project.pk).update(recording_consent=False)  # sans signal
                self.lk.delete_room = mock.Mock(side_effect=LiveKitUnavailable("panne brève"))
            return room

        self.lk.create_room = create_then_withdraw
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        self.assertTrue(Consultation.objects.get(pk=cid).livekit_stop_pending)
        self.assertEqual(self.post(cid, "join").status_code, 503)

    def test_pending_stop_is_done_at_join_when_livekit_is_back(self):
        cid, room = self.started_call()
        Consultation.objects.filter(pk=cid).update(livekit_stop_pending=True)
        Project.objects.filter(pk=self.project.pk).update(recording_consent=False)
        r = self.post(cid, "join")
        self.assertEqual(r.status_code, 200)
        self.assertIn(room, self.lk.deleted)
        self.assertFalse(Consultation.objects.get(pk=cid).livekit_stop_pending)

    def test_room_deletion_failure_alone_is_retried(self):
        cid, _ = self.started_call()
        self.lk.delete_room = mock.Mock(side_effect=LiveKitUnavailable("panne"))
        self.project.recording_consent = False
        self.project.save()
        self.assertTrue(Consultation.objects.get(pk=cid).livekit_stop_pending)

    def test_sweep_never_removes_the_only_copy_of_an_untranscribed_call(self):
        """Webhooks perdus et LiveKit injoignable à la fin : l'appel reste « ended » sans morceau ; le fichier sur le
        disque est la seule copie de l'audio. Avant : effacé 30 min plus tard."""
        cid, room = self.started_call()
        self.lk.list_egress = mock.Mock(side_effect=LiveKitUnavailable("arrêté"))
        self.post(cid, "end")
        Consultation.objects.filter(pk=cid).update(ended_at=timezone.now() - timedelta(days=2))
        path = os.path.join(self.recordings_dir, room, "piste.ogg")
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(b"OggS")
        stamp = (timezone.now() - timedelta(days=2)).timestamp()
        os.utime(path, (stamp, stamp))
        call_command("synchroniser_livekit", stdout=StringIO())
        self.assertTrue(os.path.exists(path))

    def test_late_room_finished_of_a_replaced_room_is_recognized_by_its_id(self):
        cid, room = self.started_call()
        current = Consultation.objects.get(pk=cid).room_sid
        self.assertEqual(current, "RM_1")
        self.webhook("participant_joined", "EV_1", room=room)
        self.lk.rooms.pop(room)
        self.webhook("room_finished", "EV_2", room=room, room_sid="RM_0")  # ancienne salle
        self.assertEqual(Consultation.objects.get(pk=cid).status, "in_progress")
        self.webhook("room_finished", "EV_3", room=room, room_sid=current)  # la salle actuelle
        self.assertEqual(Consultation.objects.get(pk=cid).status, "interrupted")


class ApiErrorTranslationTests(LiveKitTestCase):
    """Le vrai Api._call (le faux LiveKit le remplace partout ailleurs)."""

    def call(self, exc, ignore=()):
        from consultations.livekit import Api

        async def fail(lk):
            raise exc

        return Api()._call(fail, ignore=ignore)

    def test_outages_become_livekit_unavailable(self):
        import aiohttp
        from google.protobuf.message import DecodeError

        for exc in (aiohttp.ClientConnectionError("refus"), TimeoutError(), DecodeError("pas du protobuf"),
                    api.TwirpError("unavailable", "surchargé", status=503)):
            with self.subTest(type(exc).__name__), self.assertRaises(LiveKitUnavailable):
                self.call(exc)

    def test_ignored_server_codes_are_a_success(self):
        self.assertIsNone(self.call(api.TwirpError("not_found", "salle inconnue", status=404), ignore={"not_found"}))

    def test_a_bug_is_not_mistaken_for_an_outage(self):
        with self.assertRaises(ValueError):
            self.call(ValueError("bogue"))


class ReviewOfFixesUploadAndSettingsTests(ConsultationTestCase):
    def test_file_just_over_the_limit_gets_413_not_400(self):
        """Taille annoncée sous la marge mais fichier trop gros : coupé à la réception, et la réponse le dit."""
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        with self.settings(RECORDING_MAX_BYTES=1000):
            r = self.upload(cid)  # WAV de 32 Ko
        self.assertEqual((r.status_code, r.json()["code"]), (413, "invalid_recording"))
        self.assertEqual(Artifact.objects.count(), 0)

    def test_https_mode_does_not_redirect_the_livekit_webhook(self):
        """Avant : DJANGO_HTTPS=1 redirigeait le webhook (http interne) vers https : LiveKit le perdait."""
        import importlib
        import re

        import config.settings as conf

        with mock.patch.dict(os.environ, {"DJANGO_HTTPS": "1", "DJANGO_DEBUG": "1"}):
            importlib.reload(conf)
            exempt, redirect = conf.SECURE_REDIRECT_EXEMPT, conf.SECURE_SSL_REDIRECT
        importlib.reload(conf)
        self.assertTrue(redirect)
        self.assertTrue(any(re.search(p, "api/webhooks/livekit/") for p in exempt))
        self.assertFalse(any(re.search(p, "api/consultations/") for p in exempt))

    def test_one_consultation_in_error_does_not_stop_the_withdrawal(self):
        first_appt = self.appointment
        second_appt = Appointment.objects.create(project=self.project, expert=self.humai)
        self.as_user(self.humai)
        ids = []
        for appt in (first_appt, second_appt):
            cid = self.client.post("/api/consultations/", {"appointment_id": str(appt.id)}, format="json").data["id"]
            self.post(cid, "start")
            self.upload(cid)
            self.post(cid, "end")
            ids.append(cid)
        real = services.enforce_consent
        calls = []

        def flaky(c, actor):
            calls.append(c.pk)
            if len(calls) == 1:
                raise RuntimeError("panne")
            return real(c, actor)

        Project.objects.filter(pk=self.project.pk).update(recording_consent=False)  # sans signal
        with mock.patch("consultations.services.enforce_consent", side_effect=flaky), \
                self.assertLogs("consultations.services", "ERROR"):
            self.assertEqual(services.on_consent_withdrawn(self.project), 1)
        self.assertEqual(len(calls), 2)
        self.assertEqual(Consultation.objects.filter(status="closed_no_recording").count(), 1)
