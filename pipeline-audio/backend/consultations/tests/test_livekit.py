"""Appel en direct LiveKit, sans serveur : l'API serveur est remplacée par un faux, les webhooks sont signés
pour de vrai (même code de vérification qu'en production)."""

import base64
import hashlib
import os
import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import override_settings
from django.utils import timezone
from google.protobuf.json_format import MessageToJson
from livekit import api

from consultations import services
from consultations.commun import Artifact
from consultations.livekit import LiveKitUnavailable
from consultations.models import Consultation, LiveKitEgress

from .helpers import ConsultationTestCase

KEY, SECRET = "devkey", "secret-de-test-assez-long-0123456789"
T0 = datetime(2026, 11, 20, 14, 0, tzinfo=UTC)


class FakeLiveKit:
    """Ce que Django demande au serveur LiveKit, et ce que le serveur répondrait."""

    def __init__(self):
        self.rooms = {}  # nom -> gabarit d'enregistrement (None = pas d'enregistrement)
        self.deleted, self.stopped, self.egresses = [], [], []
        self.down = False  # serveur injoignable : toutes les requêtes échouent
        self.created, self.sids = 0, {}

    def _check(self):
        if self.down:
            raise LiveKitUnavailable("serveur arrêté")

    def create_room(self, name, egress_filepath=None):
        self._check()
        if name not in self.rooms:  # comme LiveKit : sans effet sur une salle existante (même identifiant)
            self.rooms[name] = egress_filepath
            self.created += 1
            self.sids[name] = f"RM_{self.created}"
        return SimpleNamespace(name=name, sid=self.sids[name])

    def delete_room(self, name):
        self._check()
        self.deleted.append(name)
        self.rooms.pop(name, None)

    def room_exists(self, name):
        self._check()
        return name in self.rooms

    def list_egress(self, room_name):
        self._check()
        return [e for e in self.egresses if e.room_name == room_name]

    def stop_egress(self, egress_id):
        self._check()
        self.stopped.append(egress_id)


def ns(dt):
    return int(dt.timestamp() * 1e9)


class LiveKitTestCase(ConsultationTestCase):
    def setUp(self):
        super().setUp()
        self.recordings_dir = tempfile.mkdtemp()
        self._lk_override = override_settings(
            LIVEKIT_URL="ws://livekit.test:7880", LIVEKIT_API_URL="http://livekit.test:7880", LIVEKIT_API_KEY=KEY,
            LIVEKIT_API_SECRET=SECRET, LIVEKIT_EGRESS_DIR="/out", LIVEKIT_RECORDINGS_DIR=self.recordings_dir)
        self._lk_override.enable()
        self.lk = FakeLiveKit()
        self._patch = mock.patch("consultations.livekit._api", return_value=self.lk)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._lk_override.disable()
        shutil.rmtree(self.recordings_dir, ignore_errors=True)
        super().tearDown()

    # --- outils ---

    def started_call(self):
        self.as_user(self.humai)
        cid = self.create()
        self.post(cid, "start")
        return cid, Consultation.objects.get(pk=cid).room_name

    def egress(self, room, egress_id, who, status="EGRESS_ACTIVE", started=T0, write_file=True, ext=".ogg"):
        """Informations d'enregistrement telles que LiveKit les envoie ; écrit le fichier si l'enregistrement est fini."""
        filename = f"{room}/{who}__TR_{egress_id}__{started:%Y-%m-%dT%H%M%S}{ext}"
        location = f"/out/{filename}"
        if status == "EGRESS_COMPLETE" and write_file:
            path = os.path.join(self.recordings_dir, *filename.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"OggS\x00\x02" + b"\x00" * 200)
            # l'egress écrit aussi un manifeste par piste (vu à l'essai réel)
            with open(os.path.join(os.path.dirname(path), f"{egress_id}.json"), "w") as f:
                f.write('{"egress_id": "%s"}' % egress_id)
        return api.EgressInfo(
            egress_id=egress_id, room_name=room, status=api.EgressStatus.Value(status),
            track=api.TrackEgressRequest(room_name=room, track_id=f"TR_{egress_id}"),
            file_results=[api.FileInfo(filename=filename, location=location, started_at=ns(started))],
        )

    def webhook(self, event_name, event_id, *, egress_info=None, room=None, room_sid="", secret=SECRET):
        event = api.WebhookEvent(event=event_name, id=event_id, created_at=1)
        if egress_info is not None:
            event.egress_info.CopyFrom(egress_info)
        if room is not None:
            event.room.CopyFrom(api.Room(name=room, sid=room_sid))
        body = MessageToJson(event)
        digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        token = api.AccessToken(KEY, secret).with_sha256(digest).to_jwt()
        return self.client.generic("POST", "/api/webhooks/livekit/", body, content_type="application/webhook+json",
                                   HTTP_AUTHORIZATION=token)

    def everyone_leaves(self, room, n=1):
        """Quelqu'un est entré, puis tout le monde est parti : LiveKit ferme la salle et le dit."""
        self.webhook("participant_joined", f"EV_join_{n}", room=room)
        self.lk.rooms.pop(room, None)
        return self.webhook("room_finished", f"EV_finished_{n}", room=room)

    def source_files(self):
        return [f for _, _, files in os.walk(self.recordings_dir) for f in files]


class RoomAndTokenTests(LiveKitTestCase):
    def test_start_creates_room_with_per_track_recording(self):
        cid, room = self.started_call()
        self.assertEqual(room, f"consultation-{cid}")
        self.assertEqual(self.lk.rooms[room], f"/out/{room}/{{publisher_identity}}__{{track_id}}__{{time}}")

    def test_no_consent_means_room_without_recording(self):
        self.project.recording_consent = False
        self.project.save()
        _, room = self.started_call()
        self.assertIsNone(self.lk.rooms[room])
        r = self.post(Consultation.objects.get().id, "join")
        self.assertFalse(r.data["recording"])

    def test_each_participant_gets_own_token(self):
        cid, room = self.started_call()
        verifier = api.TokenVerifier(KEY, SECRET)
        for user, role, can_publish in [(self.client_user, "client", True), (self.humai, "humai", True),
                                        (self.admin, "admin", False)]:
            with self.subTest(role):
                self.as_user(user)
                r = self.post(cid, "join")
                self.assertEqual(r.status_code, 200)
                self.assertEqual((r.data["url"], r.data["recording"]), ("ws://livekit.test:7880", True))
                claims = verifier.verify(r.data["token"])
                self.assertEqual(claims.identity, f"{role}-{user.pk}")
                self.assertEqual(claims.video.room, room)
                self.assertTrue(claims.video.room_join)
                self.assertEqual(claims.video.can_publish, can_publish)
                self.assertNotIn(user.username, r.data["token"])  # aucun nom réel transmis à LiveKit

    def test_livekit_down_gives_503_and_join_can_retry(self):
        self.lk.down = True
        cid, _ = self.started_call()  # le démarrage n'échoue pas : la salle sera créée au /join/
        r = self.post(cid, "join")
        self.assertEqual((r.status_code, r.data["code"]), (503, "livekit_unavailable"))
        self.lk.down = False
        self.assertEqual(self.post(cid, "join").status_code, 200)

    def test_end_closes_the_room(self):
        cid, room = self.started_call()
        self.post(cid, "end")
        self.assertEqual(self.lk.deleted, [room])


class WebhookTests(LiveKitTestCase):
    def test_bad_signature_is_rejected(self):
        _, room = self.started_call()
        r = self.webhook("room_finished", "EV_1", room=room, secret="mauvais-secret-mauvais-secret-0000")
        self.assertEqual(r.status_code, 401)
        r = self.client.post("/api/webhooks/livekit/", "{}", content_type="application/webhook+json")
        self.assertEqual(r.status_code, 401)

    def test_disabled_without_livekit(self):
        with override_settings(LIVEKIT_URL=""):
            self.assertEqual(self.client.post("/api/webhooks/livekit/", "{}", content_type="application/json")
                             .status_code, 404)

    def test_same_notification_twice_is_processed_once(self):
        """Exigé par le cahier des charges : webhook appelé deux fois → un seul traitement."""
        cid, room = self.started_call()
        info = self.egress(room, "EG_1", f"humai-{self.humai.pk}", "EGRESS_COMPLETE")
        r1 = self.webhook("egress_ended", "EV_1", egress_info=info)
        r2 = self.webhook("egress_ended", "EV_1", egress_info=info)
        self.assertEqual((r1.json()["result"], r2.json()["result"]), ("ok", "duplicate"))
        self.assertEqual(Artifact.objects.filter(type="audio_recording").count(), 1)

    def test_finished_track_is_stored_with_its_speaker(self):
        cid, room = self.started_call()
        info = self.egress(room, "EG_1", f"client-{self.client_user.pk}", "EGRESS_COMPLETE")
        self.webhook("egress_ended", "EV_1", egress_info=info)
        artifact = Artifact.objects.get(type="audio_recording")
        self.assertEqual((artifact.provenance["source"], artifact.provenance["speaker"]), ("livekit", "client"))
        self.assertEqual(artifact.provenance["started_at"], T0.isoformat())
        self.assertEqual(artifact.provenance["egress_id"], "EG_1")
        self.assertEqual(self.source_files(), [])  # la copie de l'egress est effacée une fois rangée
        self.assertEqual(os.listdir(self.recordings_dir), [])  # ... et le dossier de la salle aussi
        egress = LiveKitEgress.objects.get()
        self.assertEqual((egress.ingest_state, egress.recording_part), ("ingested", 1))

    def test_unknown_room_is_ignored(self):
        info = self.egress("salle-inconnue", "EG_9", "humai-1", "EGRESS_COMPLETE")
        self.assertEqual(self.webhook("egress_ended", "EV_9", egress_info=info).json()["result"], "ignored")

    def test_path_outside_recordings_dir_is_refused(self):
        _, room = self.started_call()
        info = self.egress(room, "EG_1", f"humai-{self.humai.pk}", "EGRESS_COMPLETE")
        info.file_results[0].location = "/out/../../etc/passwd"
        self.webhook("egress_ended", "EV_1", egress_info=info)
        self.assertEqual(Artifact.objects.count(), 0)
        self.assertEqual(LiveKitEgress.objects.get().ingest_state, "skipped")

    def test_everyone_left_without_ending_is_an_interruption(self):
        cid, room = self.started_call()
        self.everyone_leaves(room)
        self.assertEqual(Consultation.objects.get(pk=cid).status, "interrupted")
        self.assertEqual(self.post(cid, "start").data["status"], "in_progress")  # reprise

    def test_room_closed_by_end_is_not_an_interruption(self):
        cid, room = self.started_call()
        self.post(cid, "end")
        self.webhook("room_finished", "EV_1", room=room)
        self.assertEqual(Consultation.objects.get(pk=cid).status, "ended")


class FullCallTests(LiveKitTestCase):
    def test_transcription_waits_for_every_track_then_interleaves_speakers(self):
        cid, room = self.started_call()
        humai, client = f"humai-{self.humai.pk}", f"client-{self.client_user.pk}"
        t_client = T0.replace(second=3)  # le client se connecte 3 s après le HumAI
        self.webhook("egress_started", "EV_1", egress_info=self.egress(room, "EG_H", humai, started=T0))
        self.webhook("egress_started", "EV_2", egress_info=self.egress(room, "EG_C", client, started=t_client))

        r = self.post(cid, "end")
        self.assertEqual(r.data["status"], "ended")  # deux pistes encore en cours d'écriture

        self.webhook("egress_ended", "EV_3", egress_info=self.egress(room, "EG_H", humai, "EGRESS_COMPLETE", T0))
        self.assertEqual(self.client.get(self.url(cid)).data["status"], "ended")  # il manque la piste du client

        self.webhook("egress_ended", "EV_4",
                     egress_info=self.egress(room, "EG_C", client, "EGRESS_COMPLETE", t_client))
        data = self.client.get(self.url(cid)).data
        self.assertEqual((data["status"], data["recordings_count"]), ("transcribed", 2))

        doc = self.client.get(self.url(cid, "transcript")).json()
        # Faux moteur : chaque piste dit 2 phrases (0-4,2 s et 4,3-9,8 s). Placées à l'heure réelle :
        self.assertEqual([(s["speaker"], s["start"]) for s in doc["segments"]],
                         [("humai", 0.0), ("client", 3.0), ("humai", 4.3), ("client", 7.3)])
        self.assertEqual(doc["duration_s"], 12.8)

    def test_lost_webhooks_are_recovered_at_end(self):
        """Aucune notification reçue : /end/ relit l'état chez LiveKit et range quand même les fichiers."""
        cid, room = self.started_call()
        self.lk.egresses = [self.egress(room, "EG_H", f"humai-{self.humai.pk}", "EGRESS_COMPLETE")]
        r = self.post(cid, "end")
        self.assertEqual((r.data["status"], r.data["recordings_count"]), ("transcribed", 1))

    def test_failed_track_does_not_block_transcription(self):
        cid, room = self.started_call()
        self.webhook("egress_ended", "EV_1",
                     egress_info=self.egress(room, "EG_H", f"humai-{self.humai.pk}", "EGRESS_COMPLETE"))
        self.webhook("egress_ended", "EV_2",
                     egress_info=self.egress(room, "EG_C", f"client-{self.client_user.pk}", "EGRESS_FAILED"))
        self.assertEqual(self.post(cid, "end").data["status"], "transcribed")

    def test_consent_withdrawn_during_call_stops_recording_and_drops_files(self):
        cid, room = self.started_call()
        self.lk.egresses = [self.egress(room, "EG_H", f"humai-{self.humai.pk}")]
        self.project.recording_consent = False
        self.project.save()
        self.post(cid, "interrupt")
        self.post(cid, "start")  # la reprise relit le consentement
        self.assertEqual(self.lk.stopped, ["EG_H"])
        # le fichier de la piste arrêtée arrive quand même : il est effacé, pas rangé
        self.webhook("egress_ended", "EV_1",
                     egress_info=self.egress(room, "EG_H", f"humai-{self.humai.pk}", "EGRESS_COMPLETE"))
        self.assertEqual(Artifact.objects.count(), 0)
        self.assertEqual(self.source_files(), [])
        self.assertEqual(self.post(cid, "end").data["status"], "closed_no_recording")

    def test_reconciliation_command(self):
        from io import StringIO

        from django.core.management import call_command

        cid, room = self.started_call()
        self.post(cid, "end")  # rien d'enregistré encore : reste « ended »
        self.lk.egresses = [self.egress(room, "EG_H", f"humai-{self.humai.pk}", "EGRESS_COMPLETE")]
        out = StringIO()
        call_command("synchroniser_livekit", stdout=out)
        self.assertEqual(Consultation.objects.get(pk=cid).status, "transcribed")
        self.assertIn("1 consultation", out.getvalue())


class ConfigCheckTests(LiveKitTestCase):
    def ids(self):
        from django.core.checks import run_checks

        return {m.id for m in run_checks() if m.id.startswith("consultations.")}

    def test_valid_config_has_no_error(self):
        self.assertEqual(self.ids(), set())

    def test_windows_rewritten_egress_dir_is_caught(self):
        """Vécu au premier essai réel : Git Bash avait réécrit /out en « C:/Program Files/Git/out »."""
        with override_settings(LIVEKIT_EGRESS_DIR="C:/Program Files/Git/out"):
            self.assertIn("consultations.E001", self.ids())

    def test_dirs_go_together(self):
        with override_settings(LIVEKIT_RECORDINGS_DIR=""):
            self.assertIn("consultations.E002", self.ids())


class ApiRequestTests(LiveKitTestCase):
    def test_room_request_records_each_track_without_manifest(self):
        """Vu à l'essai réel : sans disable_manifest, l'egress laisse un .json par piste dans le dossier."""
        from consultations.livekit import Api

        captured = []
        with mock.patch.object(Api, "_call", lambda self, fn: captured.append(fn)):
            Api().create_room("salle", "/out/salle/{publisher_identity}__{track_id}__{time}")
        fake_client = mock.Mock()
        fake_client.room.create_room.side_effect = lambda req: req  # renvoie la requête construite
        request = captured[0](fake_client)
        self.assertEqual(request.name, "salle")
        self.assertTrue(request.egress.tracks.disable_manifest)
        self.assertEqual(request.egress.tracks.filepath, "/out/salle/{publisher_identity}__{track_id}__{time}")
        self.assertEqual(request.max_participants, 3)


class ReviewRegressionTests(LiveKitTestCase):
    """Défauts trouvés par la relecture indépendante du 2026-11-20."""

    def test_late_active_notification_does_not_reopen_a_finished_track(self):
        cid, room = self.started_call()
        humai, client = f"humai-{self.humai.pk}", f"client-{self.client_user.pk}"
        self.webhook("egress_started", "EV_1", egress_info=self.egress(room, "EG_H", humai))
        self.webhook("egress_started", "EV_2", egress_info=self.egress(room, "EG_C", client))
        self.post(cid, "end")
        self.webhook("egress_ended", "EV_3", egress_info=self.egress(room, "EG_H", humai, "EGRESS_COMPLETE"))
        self.webhook("egress_updated", "EV_4", egress_info=self.egress(room, "EG_H", humai))  # en retard
        self.assertEqual(LiveKitEgress.objects.get(egress_id="EG_H").status, "EGRESS_COMPLETE")
        self.webhook("egress_ended", "EV_5", egress_info=self.egress(room, "EG_C", client, "EGRESS_COMPLETE"))
        self.assertEqual(Consultation.objects.get(pk=cid).status, "transcribed")

    def test_long_call_with_livekit_down_at_end_still_waits_for_the_track(self):
        """Appel de plus de 15 min et LiveKit injoignable à /end/ : on attend la piste au lieu de transcrire à moitié."""
        cid, room = self.started_call()
        humai, client = f"humai-{self.humai.pk}", f"client-{self.client_user.pk}"
        self.webhook("egress_ended", "EV_0", egress_info=self.egress(room, "EG_C", client, "EGRESS_COMPLETE"))
        self.webhook("egress_started", "EV_1", egress_info=self.egress(room, "EG_H", humai))
        LiveKitEgress.objects.filter(egress_id="EG_H").update(updated_at=timezone.now() - timedelta(hours=1))
        self.lk.list_egress = mock.Mock(side_effect=LiveKitUnavailable("arrêté"))
        self.assertEqual(self.post(cid, "end").data["status"], "ended")
        self.webhook("egress_ended", "EV_2", egress_info=self.egress(room, "EG_H", humai, "EGRESS_COMPLETE"))
        data = self.client.get(self.url(cid)).data
        self.assertEqual((data["status"], data["recordings_count"]), ("transcribed", 2))

    def test_track_lost_for_good_does_not_block_forever(self):
        cid, room = self.started_call()
        self.webhook("egress_ended", "EV_0",
                     egress_info=self.egress(room, "EG_C", f"client-{self.client_user.pk}", "EGRESS_COMPLETE"))
        self.webhook("egress_started", "EV_1", egress_info=self.egress(room, "EG_H", f"humai-{self.humai.pk}"))
        self.lk.list_egress = mock.Mock(side_effect=LiveKitUnavailable("arrêté"))
        self.post(cid, "end")
        Consultation.objects.filter(pk=cid).update(ended_at=timezone.now() - timedelta(hours=1))
        services.maybe_start_transcription(Consultation.objects.get(pk=cid))
        self.assertEqual(Consultation.objects.get(pk=cid).status, "transcribed")  # avec la piste reçue

    def test_track_arriving_too_late_is_deleted_not_left_on_disk(self):
        cid, room = self.started_call()
        self.lk.egresses = [self.egress(room, "EG_H", f"humai-{self.humai.pk}", "EGRESS_COMPLETE")]
        self.post(cid, "end")
        self.webhook("egress_ended", "EV_9",
                     egress_info=self.egress(room, "EG_X", f"client-{self.client_user.pk}", "EGRESS_COMPLETE"))
        self.assertEqual(LiveKitEgress.objects.get(egress_id="EG_X").ingest_state, "skipped")
        self.assertEqual(self.source_files(), [])

    def test_consent_withdrawal_removes_leftover_egress_files(self):
        self.started_call()
        room = Consultation.objects.get().room_name
        self.egress(room, "EG_H", f"humai-{self.humai.pk}", "EGRESS_COMPLETE")  # fichier écrit, jamais notifié
        self.project.recording_consent = False
        self.project.save()
        services.on_consent_withdrawn(self.project)
        self.assertEqual(self.source_files(), [])

    def test_consent_withdrawal_deletes_the_recording_room(self):
        """La salle porte la consigne d'enregistrement : elle est supprimée, /join/ en recrée une sans."""
        cid, room = self.started_call()
        self.project.recording_consent = False
        self.project.save()
        self.post(cid, "interrupt")
        self.post(cid, "start")
        self.assertIn(room, self.lk.deleted)
        self.lk.rooms.pop(room)  # LiveKit l'a supprimée
        r = self.post(cid, "join")
        self.assertFalse(r.data["recording"])
        self.assertIsNone(self.lk.rooms[room])

    def test_call_with_no_usable_track_says_so_and_accepts_an_upload(self):
        cid, room = self.started_call()
        self.lk.egresses = [self.egress(room, "EG_H", f"humai-{self.humai.pk}", "EGRESS_FAILED")]
        r = self.post(cid, "end")
        self.assertEqual(r.data["status"], "ended")
        self.assertIn("Aucun enregistrement", r.data["last_error"])
        r = self.upload(cid)  # secours : dépôt manuel
        self.assertEqual((r.data["status"], r.data["last_error"]), ("transcribed", ""))
