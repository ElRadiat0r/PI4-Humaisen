"""Choix du fournisseur de transcription selon le réglage STT_PROVIDER."""

from functools import cache

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .base import PermanentTranscriptionError, Segment, TranscriptionError, TranscriptionProvider, TranscriptResult

__all__ = ["PermanentTranscriptionError", "Segment", "TranscriptResult", "TranscriptionError", "TranscriptionProvider", "get_provider"]


@cache
def _build(name: str, model: str, device: str, compute_type: str) -> TranscriptionProvider:
    if name == "fake":
        from .fake import FakeTranscriptionProvider

        return FakeTranscriptionProvider()
    if name == "faster-whisper":
        from .faster_whisper_provider import FasterWhisperProvider

        return FasterWhisperProvider(model=model, device=device, compute_type=compute_type)
    raise ImproperlyConfigured(f"STT_PROVIDER inconnu : {name!r}")


def get_provider() -> TranscriptionProvider:
    return _build(settings.STT_PROVIDER, settings.STT_MODEL, settings.STT_DEVICE, settings.STT_COMPUTE_TYPE)
