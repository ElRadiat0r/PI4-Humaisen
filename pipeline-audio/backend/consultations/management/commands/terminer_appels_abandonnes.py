"""Termine les appels laissés ouverts : coupure jamais reprise (les participants ont fermé l'onglet sans « Terminer »)
depuis CALL_INTERRUPTED_TIMEOUT_S, ou appel « en cours » depuis plus de CALL_MAX_DURATION_S. Sans cela ils ne
seraient jamais transcrits, ni purgés. L'audio déjà reçu est transcrit comme après un /end/ normal.

    python manage.py terminer_appels_abandonnes [--essai-a-blanc]

À lancer régulièrement (cron toutes les 5 min, ou Celery beat), avec synchroniser_livekit.
"""

from django.core.management.base import BaseCommand

from consultations import services


class Command(BaseCommand):
    help = "Termine les appels interrompus depuis trop longtemps ou trop longs."

    def add_arguments(self, parser):
        parser.add_argument("--essai-a-blanc", action="store_true", help="Lister sans rien terminer.")

    def handle(self, *args, essai_a_blanc=False, **options):
        done = services.end_abandoned_calls(dry_run=essai_a_blanc)
        for consultation_id, reason in done:
            self.stdout.write(f"{consultation_id} : {reason}")
        suffix = " (essai à blanc)" if essai_a_blanc else ""
        self.stdout.write(self.style.SUCCESS(f"{len(done)} appel(s) terminé(s){suffix}"))
