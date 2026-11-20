"""Efface l'audio des appels terminés depuis plus de N jours, transcrits ou non (le transcript, lui, est gardé :
il sert au CR).

    python manage.py purger_audio                 # N = RECORDING_RETENTION_DAYS (0 = désactivé)
    python manage.py purger_audio --jours 30 --essai-a-blanc

La durée de conservation est une décision du partenaire / de l'équipe (RGPD) : désactivée tant qu'elle n'est pas fixée.
À lancer chaque jour (cron, Celery beat).
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from consultations import services
from consultations.commun import Artifact, record_audit
from consultations.models import Consultation, Status


class Command(BaseCommand):
    help = "Efface l'audio des appels terminés depuis plus de N jours."

    def add_arguments(self, parser):
        parser.add_argument("--jours", type=int, default=None)
        parser.add_argument("--essai-a-blanc", action="store_true")

    def handle(self, *args, jours=None, essai_a_blanc=False, **options):
        days = settings.RECORDING_RETENTION_DAYS if jours is None else jours
        if days <= 0:
            self.stdout.write("Durée de conservation non fixée (RECORDING_RETENTION_DAYS=0) : rien n'est effacé.")
            return
        limit = timezone.now() - timedelta(days=days)
        done_states = [Status.TRANSCRIBED, Status.TRANSCRIPTION_FAILED, Status.ENDED]
        candidates = Consultation.objects.filter(status__in=done_states, ended_at__lt=limit)
        total = 0
        for consultation in candidates:
            with transaction.atomic():
                c = services.locked(consultation)
                recordings = list(services.recordings_of(c))
                if not recordings or c.status not in done_states:
                    continue
                total += len(recordings)
                if essai_a_blanc:
                    continue
                files = [(a.file.storage, a.file.name) for a in recordings]
                Artifact.objects.filter(pk__in=[a.pk for a in recordings]).delete()
                transaction.on_commit(lambda files=files: [storage.delete(name) for storage, name in files])
                record_audit(None, "consultation.audio_purged", c, reason="retention", days=days,
                             recordings=len(recordings))
        suffix = " (essai à blanc)" if essai_a_blanc else ""
        self.stdout.write(self.style.SUCCESS(f"{total} enregistrement(s) audio effacé(s){suffix}"))
