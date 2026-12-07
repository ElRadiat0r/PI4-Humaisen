"""Préparation d'un brouillon à partir des contrats P1, P4 et P2 existants."""
from .clients import IncidentService
from .schemas import Court, Transcript, convertir_brouillon
from pydantic import TypeAdapter


def generer(document, dossier, question, *, connaissances, passerelle):
    """Le backend appelant doit avoir autorisé l'accès au dossier et au transcript.

    `dossier` est le format POST /contexte de P4, fourni par un adaptateur de
    plateforme de confiance. Le serveur vérifie les correspondances avant cet appel.
    Le rattachement projet P1 → dossier P3b ne se déduit pas des noms.
    """
    transcript = Transcript.model_validate(document)
    question = TypeAdapter(Court).validate_python(question, strict=True)
    # P4 utilise ce début d'échange pour affiner sa recherche ; P2 reçoit ensuite
    # le transcript attribué complet. Limite de l'extrait privé acceptée par P2.
    dossier = {**dossier, "transcript": transcript.texte_attribue()[:16000]}
    contexte = connaissances.contexte(dossier)
    reponse = passerelle.brouillon(dossier["id"], question, transcript, contexte)
    try:
        return convertir_brouillon(reponse, transcript, contexte, dossier["id"])
    except ValueError:
        raise IncidentService("passerelle", "brouillon_invalide", 502) from None
