"""Limite de taille des dépôts d'audio, appliquée pendant la réception (avant tout traitement)."""

from django.conf import settings
from django.core.files.uploadhandler import FileUploadHandler, StopUpload

MULTIPART_MARGIN = 1024 * 1024  # en-têtes et champs du formulaire autour du fichier


def max_body_bytes() -> int:
    return settings.RECORDING_MAX_BYTES + MULTIPART_MARGIN


def upload_too_large(request) -> bool:
    """La taille annoncée dépasse la limite : refusé sans rien lire."""
    try:
        return int(request.META.get("CONTENT_LENGTH") or 0) > max_body_bytes()
    except ValueError:
        return False


class MaxSizeUploadHandler(FileUploadHandler):
    """Coupe la réception si le fichier dépasse la limite (client qui ment sur la taille, envoi par morceaux)."""

    def receive_data_chunk(self, raw_data, start):
        if start + len(raw_data) > settings.RECORDING_MAX_BYTES:
            self.request.upload_too_large = True  # la vue répond 413 (le fichier n'apparaît pas dans FILES)
            raise StopUpload(connection_reset=True)
        return raw_data  # les gestionnaires suivants (mémoire / fichier temporaire) stockent normalement

    def file_complete(self, file_size):
        return None
