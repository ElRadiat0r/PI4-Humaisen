"""Reprend les transcriptions restées bloquées en « transcribing » (worker arrêté, tâche perdue).

    python manage.py relancer_transcriptions            # seuil : TRANSCRIPTION_STUCK_AFTER_S
    python manage.py relancer_transcriptions --apres 600 --essai-a-blanc

À lancer à la main ou régulièrement (cron, Celery beat).
"""

from django.conf import settings
from django.core.management.base import BaseCommand

from consultations.tasks import requeue_stuck


class Command(BaseCommand):
    help = "Remet en file (ou passe en échec) les transcriptions bloquées."

    def add_arguments(self, parser):
        parser.add_argument("--apres", type=int, default=None,
                            help="Bloquée si en file depuis plus de N secondes (défaut : TRANSCRIPTION_STUCK_AFTER_S)")
        parser.add_argument("--essai-a-blanc", action="store_true", help="Affiche sans rien changer")

    def handle(self, *args, apres=None, essai_a_blanc=False, **options):
        seuil = apres if apres is not None else settings.TRANSCRIPTION_STUCK_AFTER_S
        done = requeue_stuck(seuil, dry_run=essai_a_blanc)
        for consultation_id, action in done:
            self.stdout.write(f"{consultation_id} : {'remise en file' if action == 'requeued' else 'passée en échec'}")
        self.stdout.write(self.style.SUCCESS(f"{len(done)} transcription(s) bloquée(s) traitée(s)"
                                             + (" (essai à blanc)" if essai_a_blanc else "")))
