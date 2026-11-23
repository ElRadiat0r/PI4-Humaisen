"""Ce qu'un HumAI a le droit de voir dans un dossier.

Règles (MVP) :
- Seuls les HumAI inscrits comme intervenants du dossier y ont accès, et pas
  après la date de fin de leur accès.
- Un HumAI autre que le référent n'a accès que si le client a donné son
  consentement à la reprise (dossier.consentement_reprise).
- Référent : voit tout le dossier, y compris les CR non publiés et les transcripts.
- Reprise : voit tout le dossier, mais seulement les CR publiés (validés par un
  HumAI), et les transcripts seulement si `voir_transcripts`.
- Ponctuel : comme la reprise, limité aux branches listées.
- Une pièce « restreinte » n'est visible que par qui l'a ajoutée et les HumAI
  avec qui elle a été partagée, quel que soit le rôle.
- Un HumAI voit toujours ses propres CR et échanges.

Le backend reste responsable de l'authentification (qui est le HumAI connecté) ;
ce module décide ensuite élément par élément.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .modeles import DonneesDossier, _date


class AccesRefuse(Exception):
    pass


@dataclass(frozen=True)
class Droits:
    humai_id: str
    role: str                         # referent | reprise | ponctuel
    branches: frozenset[int] | None   # None = tout le dossier
    voir_transcripts: bool

    @property
    def tout_le_dossier(self) -> bool:
        return self.branches is None


def droits_de(d: DonneesDossier, humai_id: str, maintenant: datetime | None = None) -> Droits:
    maintenant = maintenant or datetime.now(timezone.utc)
    i = next((i for i in d.intervenants if i["humai_id"] == humai_id), None)
    if i is None:
        raise AccesRefuse(f"{humai_id} n'intervient pas sur le dossier {d.dossier['id']}.")
    if _date(i["debut"]) > maintenant or (i.get("fin") and _date(i["fin"]) <= maintenant):
        raise AccesRefuse(f"L'accès de {humai_id} au dossier {d.dossier['id']} n'est pas actif.")
    if i["role"] != "referent" and not d.dossier.get("consentement_reprise"):
        raise AccesRefuse(f"Le client n'a pas autorisé la reprise du dossier {d.dossier['id']} par un autre HumAI.")
    referent = i["role"] == "referent"
    return Droits(
        humai_id=humai_id,
        role=i["role"],
        branches=None if i.get("branches") is None else frozenset(i["branches"]),
        voir_transcripts=referent or bool(i.get("voir_transcripts")),
    )


def voit_branche(dr: Droits, branche_id: int | None) -> bool:
    # Une question pas encore rattachée (branche None) n'est visible qu'avec un accès complet.
    return dr.tout_le_dossier or (branche_id is not None and branche_id in dr.branches)


def voit_question(dr: Droits, q: dict) -> bool:
    return voit_branche(dr, q["branche_id"])


def voit_echange(dr: Droits, d: DonneesDossier, e: dict) -> bool:
    if dr.tout_le_dossier or e["humai_id"] == dr.humai_id:
        return True
    return bool(d.branches_de_l_echange(e["id"]) & dr.branches)


def voit_transcript(dr: Droits, d: DonneesDossier, e: dict) -> bool:
    return voit_echange(dr, d, e) and (dr.voir_transcripts or e["humai_id"] == dr.humai_id)


def voit_cr(dr: Droits, d: DonneesDossier, cr: dict) -> bool:
    if cr["auteur_humai_id"] == dr.humai_id:
        return True
    if cr["statut"] != "publie" and dr.role != "referent":
        return False
    return dr.tout_le_dossier or bool(d.branches_du_cr(cr) & dr.branches)


def voit_piece(dr: Droits, d: DonneesDossier, p: dict) -> bool:
    if p["ajoutee_par"] == dr.humai_id or dr.humai_id in (p.get("partagee_avec") or []):
        return True
    if p["visibilite"] == "restreinte":
        return False
    if dr.tout_le_dossier:
        return True
    if p.get("question_id") and (q := d.question(p["question_id"])):
        return voit_question(dr, q)
    if p.get("echange_id") and (e := d.echange(p["echange_id"])):
        return voit_echange(dr, d, e)
    return False  # pièce générale du dossier : réservée aux accès complets
