"""Réglages Django. Tout ce qui est secret ou dépend de l'environnement vient de variables d'environnement."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=""):
    return os.environ.get(name, default)


# Sûr par défaut : sans DJANGO_DEBUG=1, pas de mode debug, et une vraie clé secrète est exigée.
# manage.py met DJANGO_DEBUG=1 par défaut (développement) ; wsgi.py et le worker Celery ne le font pas.
DEBUG = env("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY est obligatoire hors développement (DJANGO_DEBUG=1)")
    SECRET_KEY = "dev-only-insecure-key"
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "commun_provisoire",
    "consultations",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

if env("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("POSTGRES_DB"),
            "USER": env("POSTGRES_USER"),
            "PASSWORD": env("POSTGRES_PASSWORD"),
            # 127.0.0.1 plutôt que localhost : sous Windows, localhost essaie d'abord ::1, où le conteneur
            # (lié à 127.0.0.1) n'écoute pas, et la connexion attend une minute.
            "HOST": env("POSTGRES_HOST", "127.0.0.1"),
            "PORT": env("POSTGRES_PORT", "5432"),
        }
    }
else:
    # SQLite (dev) : transactions « IMMEDIATE » + attente, sinon des webhooks LiveKit simultanés échouent
    # en « database is locked ».
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"},
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Europe/Paris"
USE_TZ = True
STATIC_URL = "static/"

# Fichiers (enregistrements, transcripts) : disque local en dev.
# En production, il suffira de changer STORAGES (ex. django-storages S3) : le code passe par default_storage.
MEDIA_ROOT = BASE_DIR / "media"
MEDIA_URL = "media/"

# HTTPS : derrière le proxy de production (qui doit fixer X-Forwarded-Proto), DJANGO_HTTPS=1 active la redirection
# vers https, les cookies réservés à https et HSTS. Désactivé par défaut (développement en http).
if env("DJANGO_HTTPS") == "1":
    SECURE_SSL_REDIRECT = True
    # Le webhook LiveKit arrive souvent en http interne (sans le proxy) : une redirection le perdrait.
    SECURE_REDIRECT_EXEMPT = [r"^api/webhooks/"]
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(env("DJANGO_HSTS_SECONDS", "3600"))

# L'authentification est du ressort de T3 : on garde les mécanismes standards de DRF en attendant.
REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.BasicAuthentication",
    ],
}

# --- Pipeline audio ---
STT_PROVIDER = env("STT_PROVIDER", "fake")
STT_MODEL = env("STT_MODEL", "small")
STT_DEVICE = env("STT_DEVICE", "cpu")
STT_COMPUTE_TYPE = env("STT_COMPUTE_TYPE", "int8")
STT_LANGUAGE = env("STT_LANGUAGE", "fr") or None
# "sync" : transcription juste après le commit, dans la requête (dev, démo sans Redis).
# "celery" : transcription par un worker Celery, avec relances automatiques.
TRANSCRIPTION_MODE = env("TRANSCRIPTION_MODE", "sync")
TRANSCRIPTION_MAX_RETRIES = int(env("TRANSCRIPTION_MAX_RETRIES", "3"))
TRANSCRIPTION_RETRY_DELAY_S = int(env("TRANSCRIPTION_RETRY_DELAY_S", "30"))  # doublé à chaque essai
TRANSCRIPTION_TIME_LIMIT_S = int(env("TRANSCRIPTION_TIME_LIMIT_S", "3600"))  # au-delà, l'essai est interrompu
# « relancer_transcriptions » reprend celles en « transcribing » sans aucun essai commencé depuis ce délai : plus
# qu'un essai complet + le plus long délai de relance, pour ne jamais doubler une série qui travaille encore.
TRANSCRIPTION_STUCK_AFTER_S = int(env(
    "TRANSCRIPTION_STUCK_AFTER_S",
    str(TRANSCRIPTION_TIME_LIMIT_S + TRANSCRIPTION_RETRY_DELAY_S * 2**TRANSCRIPTION_MAX_RETRIES + 600),
))
RECORDING_MAX_BYTES = int(env("RECORDING_MAX_MB", "200")) * 1024 * 1024
RECORDING_MAX_PARTS = int(env("RECORDING_MAX_PARTS", "50"))  # morceaux déposés à la main par consultation
# Audio effacé N jours après la transcription (commande purger_audio) ; 0 = pas de durée fixée (décision du partenaire).
RECORDING_RETENTION_DAYS = int(env("RECORDING_RETENTION_DAYS", "0"))
RECORDING_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".oga", ".opus", ".webm", ".flac", ".mp4"}

# Appels laissés ouverts (commande terminer_appels_abandonnes) : coupure jamais reprise, ou appel trop long.
CALL_INTERRUPTED_TIMEOUT_S = int(env("CALL_INTERRUPTED_TIMEOUT_S", "1800"))  # coupure de plus de 30 min
CALL_MAX_DURATION_S = int(env("CALL_MAX_DURATION_S", "21600"))  # « en cours » depuis plus de 6 h

# --- Appel en direct (LiveKit). Sans LIVEKIT_URL : pas d'appel en direct, le dépôt de fichier reste possible. ---
LIVEKIT_URL = env("LIVEKIT_URL")  # adresse vue par le navigateur, ex. ws://localhost:7880
LIVEKIT_API_URL = env("LIVEKIT_API_URL", LIVEKIT_URL)  # adresse vue par Django (souvent la même)
LIVEKIT_API_KEY = env("LIVEKIT_API_KEY")
LIVEKIT_API_SECRET = env("LIVEKIT_API_SECRET")
LIVEKIT_TOKEN_TTL_S = int(env("LIVEKIT_TOKEN_TTL_S", "7200"))
# Enregistrement par participant (egress auto-hébergé) : chemin des fichiers VU PAR LE CONTENEUR EGRESS, et le même
# dossier vu par Django (volume partagé). Vide = pas d'enregistrement automatique pendant l'appel.
LIVEKIT_EGRESS_DIR = env("LIVEKIT_EGRESS_DIR")  # ex. /out
LIVEKIT_RECORDINGS_DIR = env("LIVEKIT_RECORDINGS_DIR")  # ex. /chemin/vers/recordings
LIVEKIT_EMPTY_TIMEOUT_S = int(env("LIVEKIT_EMPTY_TIMEOUT_S", "300"))  # salle fermée après 5 min vide
LIVEKIT_DEPARTURE_TIMEOUT_S = int(env("LIVEKIT_DEPARTURE_TIMEOUT_S", "60"))  # ... ou 60 s après le dernier départ
# Un enregistrement sans nouvelles depuis ce délai n'est plus attendu (webhook perdu) : la transcription peut partir.
LIVEKIT_EGRESS_GRACE_S = int(env("LIVEKIT_EGRESS_GRACE_S", "900"))

# --- Celery (file de tâches, proposition à valider avec l'équipe) ---
CELERY_BROKER_URL = env("CELERY_BROKER_URL", "redis://localhost:6379/0")
CELERY_TASK_ACKS_LATE = True  # si le worker meurt en pleine transcription, la tâche est rejouée
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1  # une transcription à la fois par processus (tâches longues)
CELERY_TASK_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
