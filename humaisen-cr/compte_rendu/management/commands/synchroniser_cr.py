from django.core.management.base import BaseCommand
from compte_rendu.models import LiaisonDossier
from compte_rendu.services import synchroniser


class Command(BaseCommand):
    help = "Reprend les notifications en attente, dans l'ordre ; ne rejoue pas les créations ambiguës."

    def handle(self, *args, **options):
        total = 0
        for pk in LiaisonDossier.objects.filter(comptes_rendus__evenements__envoi__in=["en_attente", "en_cours"]).values_list(
                "pk", flat=True).distinct():
            total += synchroniser(pk)
        self.stdout.write(f"{total} notification(s) transmise(s).")
