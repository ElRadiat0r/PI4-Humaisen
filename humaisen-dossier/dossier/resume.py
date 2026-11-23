"""Résumé automatique du dossier, recalculé à chaque CR publié.

Version sans LLM (« extractive ») : on reprend, branche par branche, la réponse
de l'expert et les recommandations des CR publiés. Rien n'est inventé : tout
vient d'un CR validé par un HumAI, et chaque partie cite ses CR.

Pour un résumé rédigé par un LLM via la passerelle IA (personne 2), écrire une
classe avec la même méthode `resumer` et la passer à `depot.mettre_a_jour_resume`.
"""
from __future__ import annotations

import re
from typing import Protocol

from .modeles import DonneesDossier, _date, pluriel


class Resumeur(Protocol):
    methode: str

    def resumer(self, d: DonneesDossier) -> list[dict]:
        """Renvoie une partie par branche : [{"branche_id", "texte", "cr_ids"}]."""
        ...


class ResumeurExtractif:
    methode = "extractif"

    def resumer(self, d: DonneesDossier) -> list[dict]:
        crs = d.crs_courants()
        parties = []
        for b in sorted(d.branches, key=lambda b: _date(b["creee_le"])):
            qs = [q for q in d.questions if q["branche_id"] == b["id"]]
            if not qs:
                continue
            statuts = [d.statut_question(q) for q in qs]
            crs_b = [c for c in crs if b["id"] in d.branches_du_cr(c)]
            phrases = [f"{pluriel(len(qs), 'question')} : {_compte(statuts)}."]
            for c in crs_b:
                ct = c["contenu"]
                date = _date(c["publie_le"]).strftime("%d/%m/%Y")
                phrase = f"CR du {date} ({d.nom_humai(c['valide_par'])}) : {premiere_phrase(ct.get('reponse_expert', ''))}"
                if ct.get("recommandations"):
                    phrase += " Recommandations : " + " ; ".join(ct["recommandations"][:3]) + "."
                phrases.append(phrase)
            if not crs_b:
                phrases.append("Aucun CR publié pour l'instant.")
            parties.append({"branche_id": b["id"], "titre": b["titre"], "texte": " ".join(phrases),
                            "cr_ids": [c["id"] for c in crs_b]})
        return parties


def _compte(statuts: list[str]) -> str:
    noms = {"repondue": ("répondue", "répondues"), "partielle": ("avec réponse partielle", "avec réponse partielle"),
            "ouverte": ("ouverte", "ouvertes"), "close": ("close", "closes")}
    return ", ".join(pluriel(statuts.count(s), *noms[s]) for s in noms if statuts.count(s))


def premiere_phrase(texte: str, max_car: int = 280) -> str:
    texte = " ".join(texte.split())
    m = re.match(r"(.+?[.!?])(\s|$)", texte)
    phrase = m.group(1) if m else texte
    return phrase if len(phrase) <= max_car else phrase[: max_car - 1].rstrip() + "…"
