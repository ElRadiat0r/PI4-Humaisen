"""Photo d'un dossier en mémoire, et règles de lecture communes.

Les modules `droits`, `reprise` et `resume` ne parlent pas à la base : ils
travaillent sur un `DonneesDossier` (chargé par `depot.charger`). On peut donc
les tester sans PostgreSQL, et l'autre équipe peut les réutiliser avec ses
propres modèles Django en construisant le même objet.

Chaque liste contient des dict avec les colonnes des tables de db/schema.sql.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class DonneesDossier:
    dossier: dict
    intervenants: list[dict] = field(default_factory=list)
    branches: list[dict] = field(default_factory=list)
    questions: list[dict] = field(default_factory=list)
    liens: list[dict] = field(default_factory=list)
    echanges: list[dict] = field(default_factory=list)
    echange_questions: list[dict] = field(default_factory=list)   # {echange_id, question_id}
    pieces: list[dict] = field(default_factory=list)
    crs: list[dict] = field(default_factory=list)
    cr_questions: list[dict] = field(default_factory=list)        # {cr_id, question_id, reponse}
    resume: dict | None = None                                    # dernière ligne de resume_dossier

    # --- accès rapides -------------------------------------------------------

    def question(self, qid: int) -> dict | None:
        return next((q for q in self.questions if q["id"] == qid), None)

    def branche(self, bid: int | None) -> dict | None:
        return next((b for b in self.branches if b["id"] == bid), None)

    def echange(self, eid: int | None) -> dict | None:
        return next((e for e in self.echanges if e["id"] == eid), None)

    def cr(self, cid: int) -> dict | None:
        return next((c for c in self.crs if c["id"] == cid), None)

    def nom_humai(self, humai_id: str | None) -> str | None:
        if humai_id and humai_id == self.dossier.get("client_id"):
            return "le client"
        i = next((i for i in self.intervenants if i["humai_id"] == humai_id), None)
        return (i or {}).get("nom_affiche") or humai_id

    def questions_de_l_echange(self, eid: int) -> list[int]:
        return [x["question_id"] for x in self.echange_questions if x["echange_id"] == eid]

    def questions_du_cr(self, cr: dict) -> dict[int, str]:
        """{question_id: 'complete' | 'partielle'} ; à défaut, les questions de l'échange."""
        qs = {x["question_id"]: x["reponse"] for x in self.cr_questions if x["cr_id"] == cr["id"]}
        return qs or {q: "partielle" for q in self.questions_de_l_echange(cr["echange_id"])}

    def branches_du_cr(self, cr: dict) -> set[int]:
        return {q["branche_id"] for qid in self.questions_du_cr(cr) if (q := self.question(qid)) and q["branche_id"]}

    def branches_de_l_echange(self, eid: int) -> set[int]:
        return {q["branche_id"] for qid in self.questions_de_l_echange(eid)
                if (q := self.question(qid)) and q["branche_id"]}

    # --- règles métier communes ----------------------------------------------

    def crs_courants(self) -> list[dict]:
        """CR publiés qui n'ont pas été remplacés par une version publiée plus récente.

        Ce sont les seuls qui comptent dans la reprise et le résumé.
        """
        publies = [c for c in self.crs if c["statut"] == "publie"]
        remplaces = {c["remplace_cr_id"] for c in publies if c.get("remplace_cr_id")}
        return sorted((c for c in publies if c["id"] not in remplaces), key=lambda c: _date(c["publie_le"]))

    def versions_precedentes(self, cr: dict) -> list[int]:
        """Ids des versions antérieures d'un CR (de la plus récente à la plus ancienne)."""
        ids, courant = [], cr
        while courant and courant.get("remplace_cr_id"):
            ids.append(courant["remplace_cr_id"])
            courant = self.cr(courant["remplace_cr_id"])
        return ids

    def statut_question(self, q: dict) -> str:
        """'close' (à la main), 'repondue', 'partielle' ou 'ouverte', d'après les CR publiés."""
        if q.get("close_le"):
            return "close"
        reponses = [self.questions_du_cr(c).get(q["id"]) for c in self.crs_courants()]
        if "complete" in reponses:
            return "repondue"
        if "partielle" in reponses:
            return "partielle"
        return "ouverte"


def _date(v) -> datetime:
    if isinstance(v, datetime):
        return v
    return datetime.fromisoformat(v)


def pluriel(n: int, mot: str, mots: str | None = None) -> str:
    """pluriel(2, "question") → "2 questions"."""
    return f"{n} {mot if n <= 1 else (mots or mot + 's')}"


def iso(v) -> str | None:
    if v is None:
        return None
    return v.isoformat() if isinstance(v, datetime) else str(v)
