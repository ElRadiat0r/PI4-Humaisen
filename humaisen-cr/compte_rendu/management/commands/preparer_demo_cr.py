import hashlib
import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from consultations.commun import Appointment, Artifact, Project
from consultations.models import Consultation
from compte_rendu.models import LiaisonDossier
from compte_rendu.tests.exemples import AID, CID, PID, transcript_json


class Command(BaseCommand):
    help = "Ajoute une consultation fictive et deux comptes de démonstration, sans effacer de données."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG or settings.CR_SERVICES_MODE != "demo":
            raise CommandError("Exige DJANGO_DEBUG=1 et CR_SERVICES_MODE=demo.")
        comptes = []
        for nom in ("cr_client_fictif", "cr_humai_fictif"):
            user, cree = get_user_model().objects.get_or_create(username=nom, defaults={"first_name": "DEMO_CR"})
            if not cree and user.first_name != "DEMO_CR":
                raise CommandError("Un compte homonyme non fictif existe : aucune modification autorisée.")
            if cree:
                user.set_password("demo-cr-2026")
                user.save()
            comptes.append(user)
        client, humai = comptes
        project, _ = Project.objects.get_or_create(pk=PID, defaults={"owner": client,
            "problem_statement": "Boutique fictive : prévoir les encaissements et les dépenses.",
            "domain": "finance_pme", "recording_consent": True})
        if project.owner_id != client.pk:
            raise CommandError("L'identifiant de projet est déjà utilisé ailleurs.")
        appointment, _ = Appointment.objects.get_or_create(pk=AID, defaults={"project": project, "expert": humai})
        if appointment.project_id != project.pk or appointment.expert_id != humai.pk:
            raise CommandError("Le rendez-vous existant ne correspond pas à la démonstration.")
        consultation, _ = Consultation.objects.get_or_create(pk=CID, defaults={"appointment": appointment,
            "status": "transcribed", "recording_allowed": True, "transcript_version": 1})
        if consultation.appointment_id != appointment.pk:
            raise CommandError("La consultation existante ne correspond pas à la démonstration.")
        liaison, cree = LiaisonDossier.objects.get_or_create(consultation=consultation, defaults={
            "dossier_id": PID, "client_dossier_id": "client-fictif", "humai_dossier_id": "humai-fictif",
            "expert": humai, "echange_id": 1, "question": "Comment prévoir ma trésorerie ?",
            "questions_traitees": [{"question_id": 1, "reponse": "partielle"}], "demonstration": True})
        if not liaison.demonstration:
            raise CommandError("Cette liaison n'est pas une liaison de démonstration.")
        if not Artifact.objects.filter(owner_type="consultation", owner_id=consultation.pk, type="transcript").exists():
            contenu = json.dumps(transcript_json(), ensure_ascii=False).encode()
            artifact = Artifact(project=project, owner_type="consultation", owner_id=consultation.pk,
                                type="transcript", version=1, checksum=hashlib.sha256(contenu).hexdigest(), created_by=humai)
            artifact.file.save("transcript-cr-fictif.json", ContentFile(contenu), save=True)
        self.stdout.write("Démo fictive prête : /comptes-rendus/")
        self.stdout.write("Comptes : cr_humai_fictif / cr_client_fictif — mot de passe de démo : demo-cr-2026")
