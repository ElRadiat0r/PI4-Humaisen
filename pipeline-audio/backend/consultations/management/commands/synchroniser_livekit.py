"""Relit chez LiveKit l'état des enregistrements des appels en cours ou terminés (filet de sécurité si un webhook
s'est perdu : LiveKit ne garantit pas leur livraison). Range les fichiers finis et lance les transcriptions prêtes.

    python manage.py synchroniser_livekit

À lancer régulièrement (cron toutes les 5 min, ou Celery beat).
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from consultations import livekit, services
from consultations.models import Consultation, Status


class Command(BaseCommand):
    help = "Réconcilie les enregistrements LiveKit (webhooks perdus)."

    def handle(self, *args, **options):
        if not livekit.recording_enabled():
            self.stdout.write("Enregistrement LiveKit non configuré : rien à faire.")
            return
        # Appels en cours, et appels finis depuis moins de 2 délais de grâce : on interroge LiveKit.
        recent_end = timezone.now() - timedelta(seconds=2 * settings.LIVEKIT_EGRESS_GRACE_S)
        consultations = Consultation.objects.exclude(room_name="").filter(
            Q(status__in=[Status.IN_PROGRESS, Status.INTERRUPTED])
            | Q(status=Status.ENDED, ended_at__gte=recent_end))
        # Consentement retiré pendant une panne de LiveKit : refaire l'arrêt des enregistrements.
        for consultation in Consultation.objects.filter(livekit_stop_pending=True):
            livekit.retry_pending_stop(consultation)
        count = 0
        for consultation in consultations:
            livekit.sync_egresses(consultation)
            count += 1
        # Plus anciens et toujours « terminés » (LiveKit injoignable pendant tout le délai) : plus rien n'est
        # attendu, la transcription part avec ce qui est arrivé (sans interroger LiveKit).
        for consultation in Consultation.objects.exclude(room_name="").filter(status=Status.ENDED,
                                                                              ended_at__lt=recent_end):
            services.maybe_start_transcription(consultation)
            count += 1
        removed = livekit.sweep_orphan_files()
        self.stdout.write(self.style.SUCCESS(
            f"{count} consultation(s) synchronisée(s), {removed} dossier(s) de pistes orphelin(s) effacé(s)"))
