"""Vérifications de configuration du module (python manage.py check [--deploy])."""

import os

from django.conf import settings
from django.core.checks import Error, Warning, register

# Secret du serveur LiveKit de développement (deploy/livekit/livekit.yaml), public : jamais en production.
DEV_LIVEKIT_SECRET = "humaisen-dev-secret-0123456789abcdef"


@register()
def livekit_config_checks(app_configs, **kwargs):
    """Toujours lancée (runserver, migrate...) : une erreur ici rend l'enregistrement LiveKit inutilisable."""
    issues = []
    if settings.LIVEKIT_EGRESS_DIR and not settings.LIVEKIT_EGRESS_DIR.startswith("/"):
        issues.append(Error(
            f"LIVEKIT_EGRESS_DIR={settings.LIVEKIT_EGRESS_DIR!r} doit être un chemin absolu DANS le conteneur egress "
            "(ex. /out).",
            hint="Sous Git Bash, un /out exporté est réécrit en chemin Windows : export MSYS2_ENV_CONV_EXCL="
                 "LIVEKIT_EGRESS_DIR, ou définir la variable dans .env / PowerShell.",
            id="consultations.E001",
        ))
    if bool(settings.LIVEKIT_EGRESS_DIR) != bool(settings.LIVEKIT_RECORDINGS_DIR):
        issues.append(Error(
            "LIVEKIT_EGRESS_DIR et LIVEKIT_RECORDINGS_DIR vont ensemble (même dossier vu par l'egress et par Django).",
            id="consultations.E002",
        ))
    elif settings.LIVEKIT_RECORDINGS_DIR and not os.path.isdir(settings.LIVEKIT_RECORDINGS_DIR):
        issues.append(Error(f"LIVEKIT_RECORDINGS_DIR={settings.LIVEKIT_RECORDINGS_DIR!r} n'existe pas.",
                            id="consultations.E003"))
    return issues


@register(deploy=True)
def pipeline_audio_deploy_checks(app_configs, **kwargs):
    issues = []
    if settings.TRANSCRIPTION_MODE == "sync":
        issues.append(Warning(
            "TRANSCRIPTION_MODE=sync : la transcription bloque la requête HTTP (plusieurs minutes pour un long appel).",
            hint="En production : TRANSCRIPTION_MODE=celery avec un worker et Redis.",
            id="consultations.W001",
        ))
    if settings.STT_PROVIDER == "fake":
        issues.append(Warning(
            "STT_PROVIDER=fake : les transcripts sont un texte factice.",
            hint="STT_PROVIDER=faster-whisper (ou l'adaptateur de la passerelle de P2).",
            id="consultations.W002",
        ))
    if settings.LIVEKIT_URL and not (settings.LIVEKIT_API_KEY and settings.LIVEKIT_API_SECRET):
        issues.append(Warning(
            "LIVEKIT_URL est défini sans LIVEKIT_API_KEY / LIVEKIT_API_SECRET.",
            id="consultations.W003",
        ))
    if settings.LIVEKIT_API_SECRET == DEV_LIVEKIT_SECRET:
        issues.append(Warning(
            "LIVEKIT_API_SECRET est le secret public du serveur de développement : n'importe qui peut fabriquer des "
            "jetons (écoute des appels) et de fausses notifications.",
            hint="Générer une paire de clés (livekit-server generate-keys) et la passer par l'environnement.",
            id="consultations.W004",
        ))
    return issues
