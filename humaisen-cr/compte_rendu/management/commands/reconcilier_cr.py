from django.core.management.base import BaseCommand, CommandError
from compte_rendu.metier import ErreurMetier
from compte_rendu.models import Evenement
from compte_rendu.services import reconcilier


class Command(BaseCommand):
    help = "Rapproche un envoi ambigu d'un CR distant existant après vérification intégrale ; ne crée rien."

    def add_arguments(self, parser):
        parser.add_argument("evenement_id", type=int)
        parser.add_argument("cr_distant_id", type=int)

    def handle(self, *args, **options):
        try:
            reconcilier(options["evenement_id"], options["cr_distant_id"])
        except (ErreurMetier, Evenement.DoesNotExist) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write("Envoi rapproché du compte rendu distant vérifié.")
