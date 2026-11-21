from .base import PermanentTranscriptionError, Segment, TranscriptionError, TranscriptResult


class FasterWhisperProvider:
    """Transcription locale et gratuite avec faster-whisper (pip install -r requirements-stt.txt).

    Le modèle est chargé au premier appel puis gardé en mémoire (le chargement prend plusieurs secondes).
    """

    name = "faster-whisper"

    def __init__(self, model: str = "small", device: str = "cpu", compute_type: str = "int8"):
        self.model = model
        self.device = device
        self.compute_type = compute_type
        self._whisper = None

    def _load(self):
        if self._whisper is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise PermanentTranscriptionError("faster-whisper n'est pas installé (requirements-stt.txt)") from exc
            self._whisper = WhisperModel(self.model, device=self.device, compute_type=self.compute_type)
        return self._whisper

    def transcribe(self, audio_path: str, language: str | None = None) -> TranscriptResult:
        whisper = self._load()
        try:
            raw_segments, info = whisper.transcribe(audio_path, language=language, vad_filter=True)
            segments = [
                Segment(round(s.start, 2), round(s.end, 2), s.text.strip())
                for s in raw_segments  # générateur : la transcription a lieu ici
                if s.text.strip()
            ]
        except Exception as exc:
            # Erreur de décodage (PyAV) : le fichier est illisible, inutile de réessayer.
            if type(exc).__module__.split(".")[0] == "av":
                raise PermanentTranscriptionError(f"Audio illisible : {exc}") from exc
            # PyAV ne trouve aucun flux audio (fichier vidéo seule) : decode_audio lève IndexError (vérifié).
            if isinstance(exc, IndexError):
                raise PermanentTranscriptionError("Aucune piste audio dans le fichier") from exc
            raise TranscriptionError(f"faster-whisper : {exc}") from exc  # mémoire, etc. : on réessaiera
        return TranscriptResult(
            language=info.language,
            duration_s=round(info.duration, 2),
            segments=segments,
            provider=self.name,
            model=self.model,
        )
