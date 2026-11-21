"""Construction du document transcript (contrat avec P3a : docs/contrats/transcript.schema.json).

Deux façons de placer les morceaux sur la ligne de temps de la consultation :
- **pistes horodatées** (appel LiveKit : un fichier par participant, avec l'heure réelle de début) : chaque morceau
  est placé à son heure de début, les segments de tous les participants sont triés par temps, et le locuteur
  vient de la piste (`client` / `humai`) ;
- **morceaux sans horodatage** (dépôt manuel) : ils sont mis bout à bout, le morceau n est décalé de la durée
  cumulée des précédents (ex. avant et après une coupure).
Mélange des deux (dépôt de secours pendant un appel LiveKit) : les pistes horodatées gardent leur place réelle, les
morceaux sans heure sont ajoutés à la suite, dans leur ordre.
"""

from datetime import UTC, datetime

from .stt import TranscriptResult

SCHEMA_VERSION = 1
SPEAKERS = {"client", "humai"}
SEGMENT_KEYS = ("id", "start", "end", "speaker", "text", "recording_part", "recording_offset_s")


def _provenance(recording) -> dict:
    return getattr(recording, "provenance", None) or {}


def _started_at(recording) -> datetime | None:
    value = _provenance(recording).get("started_at")
    return datetime.fromisoformat(value) if value else None


def _speaker(recording) -> str:
    speaker = _provenance(recording).get("speaker")
    return speaker if speaker in SPEAKERS else "unknown"


def build_transcript_document(consultation, version: int, parts: list[tuple[object, TranscriptResult]],
                              created_at: datetime) -> dict:
    """Assemble le transcript final. `parts` : liste (enregistrement, résultat de transcription), dans l'ordre
    des morceaux. L'enregistrement fournit `version` (n° du morceau) et `provenance` (speaker, started_at)."""
    if not parts:
        raise ValueError("Aucun morceau à assembler")

    starts = [_started_at(rec) for rec, _ in parts]
    timed_starts = [s for s in starts if s]
    origin = min(timed_starts) if timed_starts else None
    # Pistes horodatées d'abord (place réelle), puis les morceaux sans heure, à la suite.
    ordered = [(p, s) for p, s in zip(parts, starts) if s] + [(p, s) for p, s in zip(parts, starts) if not s]

    segments = []
    end_of_call = 0.0
    for (recording, result), started in ordered:
        offset = (started - origin).total_seconds() if started else end_of_call
        track_speaker = _speaker(recording)
        for seg in result.segments:
            segments.append(
                {
                    "start": round(seg.start + offset, 2),
                    "end": round(seg.end + offset, 2),
                    "speaker": track_speaker if seg.speaker == "unknown" else seg.speaker,
                    "text": seg.text,
                    "recording_part": getattr(recording, "version", None),
                    "recording_offset_s": round(seg.start, 2),
                }
            )
        end_of_call = max(end_of_call, offset + result.duration_s)

    segments.sort(key=lambda s: (s["start"], s["end"]))
    for i, seg in enumerate(segments):
        seg["id"] = i

    first = parts[0][1]
    language = next((r.language for _, r in parts if r.language), None)
    return {
        "schema_version": SCHEMA_VERSION,
        "consultation_id": str(consultation.id),
        "appointment_id": str(consultation.appointment_id),
        "project_id": str(consultation.appointment.project_id),
        "version": version,
        "language": language,
        "duration_s": round(end_of_call, 2),
        "stt_provider": first.provider,
        "stt_model": first.model,
        "created_at": created_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "segments": [{k: seg[k] for k in SEGMENT_KEYS} for seg in segments],
        "full_text": " ".join(s["text"] for s in segments),
    }
