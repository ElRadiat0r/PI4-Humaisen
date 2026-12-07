"""Cycle métier indépendant du choix de stockage.

Chaque fonction retourne un nouvel état : l'appelant doit le conserver atomiquement
avec son historique. Aucun objet reçu n'est modifié sur place.
"""
from copy import deepcopy
from datetime import datetime, timezone

from .metier import ErreurMetier, verifier_contenu, verifier_transition
from .schemas import QuestionTraitee


def date_iso():
    return datetime.now(timezone.utc).isoformat()


def verifier_humai(cr, acteur):
    if not acteur or acteur != cr["auteur_humai_id"]:
        raise ErreurMetier("acces_refuse", "Seul le HumAI responsable peut modifier ce compte rendu.", 403)


def verifier_revision(cr, revision):
    if type(revision) is not int or cr["revision"] != revision:
        raise ErreurMetier("revision_obsolete", "Le compte rendu a changé. Rechargez-le avant de continuer.")


def corriger(cr, acteur, revision, contenu, questions=None):
    verifier_humai(cr, acteur)
    verifier_revision(cr, revision)
    if cr["statut"] == "publie":
        raise ErreurMetier("publication_immuable", "Un compte rendu publié exige une nouvelle version.")
    suivant = deepcopy(cr)
    suivant["contenu"] = verifier_contenu(contenu, cr["sources"])
    if questions is not None:
        valides = [QuestionTraitee.model_validate(q).model_dump() for q in questions]
        if (sorted(q["question_id"] for q in valides)
                != sorted(q["question_id"] for q in cr["questions_traitees"])):
            raise ErreurMetier("questions_incoherentes", "Les questions rattachées ne peuvent pas changer.", 400)
        suivant["questions_traitees"] = valides
    suivant.update(statut="en_correction", valide_par=None, valide_le=None, revision=revision + 1)
    return suivant


def valider(cr, acteur, revision, *, confirme):
    verifier_humai(cr, acteur)
    verifier_revision(cr, revision)
    if confirme is not True:
        raise ErreurMetier("relecture_requise", "Confirmez explicitement avoir relu le compte rendu.", 400)
    verifier_transition(cr["statut"], "valide")
    verifier_contenu(cr["contenu"], cr["sources"])
    suivant = deepcopy(cr)
    suivant.update(statut="valide", valide_par=acteur, valide_le=date_iso(), revision=revision + 1)
    return suivant


def publier(cr, acteur, revision):
    verifier_humai(cr, acteur)
    verifier_revision(cr, revision)
    verifier_transition(cr["statut"], "publie")
    if cr.get("valide_par") != acteur or not cr.get("valide_le"):
        raise ErreurMetier("validation_absente", "Validation humaine introuvable.")
    suivant = deepcopy(cr)
    suivant.update(statut="publie", publie_le=date_iso(), revision=revision + 1)
    return suivant


def nouvelle_version(cr, acteur, revision, nouvel_id):
    verifier_humai(cr, acteur)
    verifier_revision(cr, revision)
    if cr["statut"] != "publie":
        raise ErreurMetier("version_interdite", "Corrigez le brouillon existant avant de créer une version.")
    suivant = deepcopy(cr)
    suivant.update(id=nouvel_id, version=cr["version"] + 1, remplace_cr_id=cr["id"],
                    statut="brouillon", revision=1, valide_par=None, valide_le=None, publie_le=None)
    return suivant


def lire(cr, acteur, *, client_id, historique=False):
    """Le client reçoit uniquement le document publié, sans les extraits privés ni la trace IA."""
    if acteur == cr["auteur_humai_id"]:
        return deepcopy(cr)
    if acteur != client_id or cr["statut"] != "publie" or historique:
        raise ErreurMetier("introuvable", "Compte rendu introuvable.", 404)
    publics = ("id", "version", "statut", "remplace_cr_id", "valide_le", "publie_le", "contenu")
    resultat = {k: deepcopy(cr[k]) for k in publics}
    resultat["sources"] = []
    for cle in cr["contenu"]["sources"]:
        source = cr["sources"][cle]
        # Liste blanche : aucune copie de texte brut ni lien vers une pièce privée.
        meta = source.get("source", source)
        resultat["sources"].append({"reference": cle, "origine": source["origine"],
                                    **{k: meta[k] for k in ("titre", "element", "item_id", "chunk_id", "version")
                                       if k in meta}})
    return resultat
