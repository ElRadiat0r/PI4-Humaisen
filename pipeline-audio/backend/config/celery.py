"""Application Celery (utilisée seulement si TRANSCRIPTION_MODE=celery).

Lancer un worker :  celery -A config worker -l info
"""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("humaisen")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
