"""Règles pures, utilisables sans serveur ni base de données."""
from copy import deepcopy

from .schemas import Contenu


class ErreurMetier(Exception):
    def __init__(self, code, detail, http=409):
        super().__init__(detail)
        self.code, self.detail, self.http = code, detail, http


TRANSITIONS = {
    "brouillon": {"en_correction", "valide"},
    "en_correction": {"valide"},
    "valide": {"en_correction", "publie"},
    "publie": set(),
}


def verifier_transition(depart, arrivee):
    if arrivee not in TRANSITIONS.get(depart, set()):
        raise ErreurMetier("transition_interdite", f"Passage impossible de {depart} à {arrivee}.")


def verifier_contenu(contenu, sources):
    valide = Contenu.model_validate(contenu).model_dump()
    if not set(valide["sources"]) <= sources.keys():
        raise ErreurMetier("source_inconnue", "Chaque source doit provenir de la génération initiale.", 400)
    return valide


def contenu_dossier(contenu, sources):
    """P3b attend des métadonnées, pas les alias T1/D1/C1 propres à P2."""
    resultat = deepcopy(contenu)
    resultat["sources"] = [deepcopy(sources[cle]) for cle in contenu["sources"]]
    return resultat


def exporter_dossier(cr):
    """Projection exacte du contrat PUT /cr ; l'id doit avoir été attribué sans collision."""
    champs = ("id", "dossier_id", "echange_id", "version", "remplace_cr_id", "statut",
              "auteur_humai_id", "valide_par", "valide_le", "publie_le", "questions_traitees")
    resultat = {champ: deepcopy(cr[champ]) for champ in champs}
    resultat["contenu"] = contenu_dossier(cr["contenu"], cr["sources"])
    return resultat
