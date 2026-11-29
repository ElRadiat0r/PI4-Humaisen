"""Démonstration en mémoire, fictive et sans réseau : python -m compte_rendu.demo."""
import json
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

import httpx

from . import cycle
from .clients import ClientConnaissances, ClientDossier
from .generation import generer
from .metier import ErreurMetier, exporter_dossier
from .tests.exemples import PID, contexte_json, cr_fictif, transcript_json


def executer():
    racine = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(racine / "humaisen-ia"))
    from passerelle.config import Config
    from passerelle.schemas import DemandeCR
    from passerelle.service import Passerelle

    evenements, historique = [], []

    def ranger_simule(request):
        cr = json.loads(request.content)
        evenements.append(deepcopy(cr))
        return httpx.Response(200, json={"cr_id": cr["id"], "statut": cr["statut"]})

    kb = ClientConnaissances("base de connaissances simulée", "http://demo.invalid",
                            transport=httpx.MockTransport(lambda r: httpx.Response(200, json=contexte_json())))
    dossier = ClientDossier("dossier simulé", "http://demo.invalid", transport=httpx.MockTransport(ranger_simule))
    try:
        with tempfile.TemporaryDirectory() as temporaire:
            config = Config("demo", "regles-fr-v1", "relecture-wav-v1", "hachage-v1", 384, "",
                            "demo-service", "demo-admin", .75, Path(temporaire) / "ia.sqlite3", (None,) * 4)
            ia = Passerelle(config)

            class AdaptateurDemo:
                def brouillon(self, dossier_id, question, transcript, contexte):
                    return ia.brouillon(DemandeCR.model_validate({
                        "dossier_id": dossier_id, "consultation_id": str(transcript.consultation_id),
                        "question": question, "transcript": transcript.texte_attribue(),
                        **contexte.model_dump(exclude_none=True),
                    }))

            try:
                contenu, sources, trace = generer(
                    transcript_json(), {"id": PID, "description": "Boutique fictive : prévoir la trésorerie."},
                    "Comment prévoir ma trésorerie ?", connaissances=kb, passerelle=AdaptateurDemo())
            finally:
                ia.fermer()

        cr = cr_fictif()
        cr.update(contenu=contenu, sources=sources, trace=trace)

        def conserver(etat):
            historique.append(deepcopy(etat))
            dossier.ranger(exporter_dossier(etat))
            print(f"Version {etat['version']} / révision {etat['revision']} : {etat['statut']}")
            return etat

        print("DÉMO FICTIVE EN MÉMOIRE — aucune sauvegarde métier ni connexion externe.")
        print("P2 exécutée en mode demo ; base de connaissances et dossier simulés.")
        print("Client : Comment prévoir ma trésorerie ?")
        print("HumAI : Préparez un tableau hebdomadaire des encaissements et des dépenses.\n")
        cr = conserver(cr)
        for titre, action in (
            ("Publication avant validation", lambda: cycle.publier(cr, "humai-fictif", 1)),
            ("Lecture du brouillon par le client", lambda: cycle.lire(cr, "client-fictif", client_id="client-fictif")),
        ):
            try:
                action()
            except ErreurMetier:
                print(f"{titre} : refusée, comme prévu.")
            else:
                raise AssertionError(f"Protection absente : {titre}")

        corrige = deepcopy(cr["contenu"])
        corrige["recommandations"] = ["Lister les encaissements et les dépenses chaque semaine."]
        corrige["prochaines_etapes"] = [{"action": "Préparer le tableau.", "qui": "client", "echeance": None}]
        corrige["points_en_suspens"] = ["Confirmer les délais de paiement des fournisseurs."]
        cr = conserver(cycle.corriger(cr, "humai-fictif", 1, corrige))
        cr = conserver(cycle.valider(cr, "humai-fictif", 2, confirme=True))
        cr = conserver(cycle.publier(cr, "humai-fictif", 3))
        public = cycle.lire(cr, "client-fictif", client_id="client-fictif")
        print("Le client peut maintenant lire :", public["contenu"]["reponse_expert"])
        version2 = conserver(cycle.nouvelle_version(cr, "humai-fictif", 4, 102))
        assert cr["statut"] == "publie" and version2["remplace_cr_id"] == cr["id"]
        print(f"{len(historique)} états gardés en mémoire ; {len(evenements)} notifications reçues par le dossier simulé.")
        print("La version 1 reste publiée. La version 2 doit être relue et validée avant publication.")
        return historique, evenements
    finally:
        kb.fermer()
        dossier.fermer()


if __name__ == "__main__":
    executer()
