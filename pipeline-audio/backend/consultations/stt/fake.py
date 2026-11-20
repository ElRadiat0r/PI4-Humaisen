from .base import Segment, TranscriptResult


class FakeTranscriptionProvider:
    """Renvoie toujours le même petit dialogue fictif, sans lire l'audio.

    Sert aux tests et au développement sans modèle installé. Le transcript produit porte
    stt_provider = "fake", donc on ne peut pas le confondre avec un vrai.
    """

    name = "fake"
    model = "fake-v1"

    def transcribe(self, audio_path: str, language: str | None = None) -> TranscriptResult:
        return TranscriptResult(
            language=language or "fr",
            duration_s=9.8,
            segments=[
                Segment(0.0, 4.2, "Bonjour, j'ai une question sur mon bail."),
                Segment(4.3, 9.8, "Bonjour, je vous écoute."),
            ],
            provider=self.name,
            model=self.model,
        )
