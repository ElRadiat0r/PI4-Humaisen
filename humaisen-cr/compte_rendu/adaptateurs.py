"""Services externes : mode désactivé par défaut, démonstration toujours explicite."""
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from pydantic import BaseModel, ConfigDict

from .clients import ClientConnaissances, ClientDossier, ClientPasserelle, IncidentService
from .metier import ErreurMetier
from .schemas import Contexte


class DossierLu(BaseModel):
    model_config = ConfigDict(strict=True)
    id: str
    client_id: str
    description: str
    domaine: str | None = None


class Lecteur(BaseModel):
    humai_id: str


class EchangeLu(BaseModel):
    model_config = ConfigDict(strict=True)
    id: int
    questions: list[int]


class Reprise(BaseModel):
    dossier: DossierLu
    lecteur: Lecteur
    echanges: list[EchangeLu]


def verifier_mode(liaison):
    mode = settings.CR_SERVICES_MODE
    if mode not in {"demo", "http"}:
        raise ErreurMetier("services_non_configures", "Configurer les services du module Compte rendu.", 503)
    if mode == "demo" and (not settings.DEBUG or not liaison.demonstration):
        raise ErreurMetier("demo_interdite", "La simulation exige un dossier fictif et le mode développement.", 503)
    if mode == "http" and liaison.demonstration:
        raise ErreurMetier("demo_isolee", "Une liaison fictive ne peut pas être envoyée aux services réels.", 503)
    return mode


class ConnaissancesDemo:
    def contexte(self, dossier):
        return Contexte.model_validate({"dossier": [
            {"origine": "dossier", "extrait": dossier["description"],
             "source": {"dossier_id": dossier["id"], "element": "description du besoin fictif"}}
        ], "corpus": []})


@contextmanager
def services_generation(liaison):
    if verifier_mode(liaison) == "demo":
        chemin = str(settings.CR_PASSERELLE_PATH)
        if chemin not in sys.path:
            sys.path.insert(0, chemin)
        from passerelle.config import Config
        from passerelle.schemas import DemandeCR
        from passerelle.service import Passerelle
        with tempfile.TemporaryDirectory() as tmp:
            config = Config("demo", "regles-fr-v1", "relecture-wav-v1", "hachage-v1", 384, "",
                            "demo-service", "demo-admin", .75, Path(tmp) / "ia.sqlite3", (None,) * 4)
            ia = Passerelle(config)

            class PasserelleDemo:
                def brouillon(self, dossier_id, question, transcript, contexte):
                    return ia.brouillon(DemandeCR.model_validate({
                        "dossier_id": dossier_id, "consultation_id": str(transcript.consultation_id),
                        "question": question, "transcript": transcript.texte_attribue(),
                        **contexte.model_dump(exclude_none=True)}))
            try:
                yield ConnaissancesDemo(), PasserelleDemo()
            finally:
                ia.fermer()
    else:
        if not settings.CR_IA_TOKEN:
            raise ErreurMetier("jeton_manquant", "Le jeton interne de la passerelle n'est pas configuré.", 503)
        kb = ClientConnaissances("connaissances", settings.CR_KB_URL)
        ia = ClientPasserelle("passerelle", settings.CR_IA_URL,
                             headers={"Authorization": f"Bearer {settings.CR_IA_TOKEN}"})
        try:
            yield kb, ia
        finally:
            kb.fermer()
            ia.fermer()


@contextmanager
def service_dossier(liaison):
    if verifier_mode(liaison) == "demo":
        class DossierDemo:
            def ranger(self, cr):
                # Numérotation réservée au monde fictif ; aucune requête HTTP.
                return {"cr_id": cr.get("id") or liaison.pk * 10000 + cr["version"], "statut": cr["statut"]}
        yield DossierDemo()
    else:
        client = ClientDossier("dossier", settings.CR_DOSSIER_URL)
        try:
            yield client
        finally:
            client.fermer()


def contexte_dossier(liaison, project):
    """Lit le contexte autorisé P3b ; aucune pièce privée n'est chargée arbitrairement."""
    if verifier_mode(liaison) == "demo":
        return {"id": liaison.dossier_id, "description": project.problem_statement, "domaine": project.domain or None}
    with service_dossier(liaison) as client:
        try:
            vue = Reprise.model_validate(client.reprise(liaison.dossier_id, liaison.humai_dossier_id))
        except ValueError:
            raise IncidentService("dossier", "contexte_dossier_invalide", 502) from None
    dossier = vue.dossier
    echange = next((e for e in vue.echanges if e.id == liaison.echange_id), None)
    qids = {q["question_id"] for q in liaison.questions_traitees}
    if (dossier.id != liaison.dossier_id or dossier.client_id != liaison.client_dossier_id
            or vue.lecteur.humai_id != liaison.humai_dossier_id
            or not echange or not qids <= set(echange.questions)):
        raise ErreurMetier("liaison_incoherente", "Le dossier ne confirme pas la liaison configurée.", 502)
    return {"id": liaison.dossier_id, "description": dossier.description, "domaine": dossier.domaine}
