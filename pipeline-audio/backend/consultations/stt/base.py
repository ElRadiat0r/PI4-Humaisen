"""Contrat de transcription. Doit rester identique à l'interface de la passerelle IA (P2).

Quand la passerelle de P2 est prête, on ajoute un adaptateur qui l'appelle et on change STT_PROVIDER :
le reste du module ne bouge pas.
"""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Segment:
    start: float  # secondes depuis le début du fichier
    end: float
    text: str
    speaker: str = "unknown"  # "client", "humai" ou "unknown" (pas de diarisation pour l'instant)


@dataclass(frozen=True)
class TranscriptResult:
    language: str | None
    duration_s: float
    segments: list[Segment] = field(default_factory=list)
    provider: str = ""
    model: str = ""


class TranscriptionError(Exception):
    """Échec de transcription côté fournisseur. Considéré comme passager : la tâche sera relancée."""


class PermanentTranscriptionError(TranscriptionError):
    """Échec qui se reproduira à chaque essai (fichier illisible, moteur non installé) : pas de relance."""


class TranscriptionProvider(Protocol):
    def transcribe(self, audio_path: str, language: str | None = None) -> TranscriptResult: ...
