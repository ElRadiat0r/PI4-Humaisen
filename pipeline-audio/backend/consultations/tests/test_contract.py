from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jsonschema
from django.test import SimpleTestCase

from consultations.stt import Segment, TranscriptResult
from consultations.transcript import build_transcript_document

from .helpers import SAMPLES_DIR, load_schema


class SampleTranscriptTests(SimpleTestCase):
    def test_samples_for_p3a_follow_the_contract(self):
        files = sorted(SAMPLES_DIR.glob("*.json"))
        self.assertGreaterEqual(len(files), 3)
        schema = load_schema()
        import json

        for path in files:
            with self.subTest(path.name):
                doc = json.loads(path.read_text(encoding="utf-8"))
                jsonschema.validate(doc, schema)
                self.assertEqual(doc["full_text"], " ".join(s["text"] for s in doc["segments"]))


class FakeConsultation:
    id = "11111111-1111-1111-1111-111111111111"
    appointment_id = "22222222-2222-2222-2222-222222222222"

    class appointment:
        project_id = "33333333-3333-3333-3333-333333333333"


def recording(part, speaker=None, started_at=None):
    return SimpleNamespace(version=part, provenance={
        "speaker": speaker, "started_at": started_at.isoformat() if started_at else None})


NOW = datetime(2026, 11, 20, 14, 32, tzinfo=UTC)


class BuildDocumentTests(SimpleTestCase):
    def test_untimed_parts_are_chained(self):
        """Dépôts manuels (sans heure de début) : mis bout à bout, comme avant et après une coupure."""
        parts = [
            (recording(1), TranscriptResult(None, 5.0, [Segment(0.5, 4.0, "Un.")], "p", "m")),
            (recording(2), TranscriptResult("fr", 3.0, [Segment(1.0, 2.0, "Deux.")], "p", "m")),
        ]
        doc = build_transcript_document(FakeConsultation, 1, parts, NOW)
        jsonschema.validate(doc, load_schema())
        self.assertEqual(doc["schema_version"], 1)
        self.assertEqual(doc["segments"][1]["start"], 6.0)
        self.assertEqual(doc["segments"][1]["recording_part"], 2)
        self.assertEqual(doc["segments"][1]["recording_offset_s"], 1.0)  # position dans le morceau 2
        self.assertEqual([s["id"] for s in doc["segments"]], [0, 1])
        self.assertEqual(doc["duration_s"], 8.0)
        self.assertEqual(doc["language"], "fr")
        self.assertEqual(doc["full_text"], "Un. Deux.")
        self.assertEqual(doc["created_at"], "2026-11-20T14:32:00Z")

    def test_participant_tracks_are_interleaved_by_real_time(self):
        """Appel LiveKit : une piste par participant, simultanées. Les répliques doivent alterner dans l'ordre réel,
        avec le bon locuteur, et non pas « toute la piste du client puis toute celle du HumAI »."""
        t0 = datetime(2026, 11, 20, 14, 0, tzinfo=UTC)
        humai = TranscriptResult("fr", 30.0, [Segment(0.0, 3.0, "Bonjour, je vous écoute."),
                                              Segment(12.0, 15.0, "Avez-vous un état des lieux ?")], "p", "m")
        client = TranscriptResult("fr", 27.0, [Segment(1.0, 6.0, "Bonjour, une question sur mon bail."),
                                               Segment(15.0, 18.0, "Oui, signé des deux côtés.")], "p", "m")
        parts = [(recording(1, "humai", t0), humai),
                 (recording(2, "client", t0 + timedelta(seconds=3)), client)]  # le client arrive 3 s après
        doc = build_transcript_document(FakeConsultation, 1, parts, NOW)
        jsonschema.validate(doc, load_schema())
        self.assertEqual([(s["speaker"], s["start"]) for s in doc["segments"]],
                         [("humai", 0.0), ("client", 4.0), ("humai", 12.0), ("client", 18.0)])
        self.assertEqual(doc["segments"][1]["recording_offset_s"], 1.0)
        self.assertEqual(doc["duration_s"], 30.0)

    def test_no_parts_is_an_error(self):
        with self.assertRaises(ValueError):
            build_transcript_document(FakeConsultation, 1, [], NOW)

    def test_manual_upload_goes_after_the_live_tracks(self):
        """Dépôt de secours pendant un appel LiveKit : les pistes gardent leur place réelle, le dépôt vient après."""
        t0 = datetime(2026, 11, 20, 14, 0, tzinfo=UTC)
        track = TranscriptResult("fr", 10.0, [Segment(0.0, 2.0, "Piste.")], "p", "m")
        upload = TranscriptResult("fr", 5.0, [Segment(1.0, 2.0, "Dépôt.")], "p", "m")
        parts = [(recording(1, "humai", t0), track), (recording(2), upload),
                 (recording(3, "client", t0 + timedelta(seconds=4)), track)]
        doc = build_transcript_document(FakeConsultation, 1, parts, NOW)
        jsonschema.validate(doc, load_schema())
        self.assertEqual([(s["speaker"], s["start"]) for s in doc["segments"]],
                         [("humai", 0.0), ("client", 4.0), ("unknown", 15.0)])
        self.assertEqual(doc["duration_s"], 19.0)  # pistes jusqu'à 14 s, puis 5 s de dépôt
