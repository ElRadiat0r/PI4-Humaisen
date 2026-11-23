"""Rattacher une nouvelle question à une question précédente du dossier.

Principe (sans LLM) : on compare la nouvelle question à toutes les questions déjà
rangées, toutes branches confondues. Chaque question précédente est représentée
par son texte ET le contenu du CR publié qui y répond : une question de suite
reprend souvent une recommandation du CR (« le délai fournisseur dont on a parlé »).

Les essais (eval/evaluer.py) montrent qu'un score seul sépare mal « suite » et
« nouveau sujet » : une question sans rapport obtient souvent 0,4 à 0,5 elle aussi.
Ce qui marque une vraie suite, c'est qu'UNE branche se détache nettement des autres.
On décide donc sur la MARGE entre la meilleure branche et sa concurrente la plus
proche, l'option « nouvelle branche » comptant comme une concurrente de score
SEUIL_NOUVELLE :

    meilleur score < SEUIL_NOUVELLE
        → « nouvelle_branche » : rien de proche, nouveau sujet ;
    marge >= MARGE_AUTO
        → « auto » : la question rejoint la branche qui se détache ;
    sinon
        → « a_valider » : on PROPOSE au HumAI les liens possibles (et la nouvelle
          branche reste une option) ; il décide.

Une question peut être rattachée à une question de n'importe quelle branche. Une
autre branche nettement liée elle aussi donne un lien « voir aussi », toujours
proposé au HumAI (jamais accepté seul).

Module pur (aucun accès base) : `depot.poser_question` l'utilise.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

from . import config
from .modeles import DonneesDossier
from .resume import premiere_phrase
from .similarite import Encodeur, cosinus

Mode = Literal["auto", "a_valider", "nouvelle_branche"]


@dataclass
class Candidat:
    question_id: int
    branche_id: int
    texte: str
    score: float


@dataclass
class LienPropose:
    question_liee_id: int
    type: Literal["suite", "voir_aussi"]
    score: float
    statut: Literal["propose", "accepte"]


@dataclass
class Decision:
    mode: Mode
    branche_id: int | None                  # branche retenue (auto) ; None sinon
    marge: float | None = None
    liens: list[LienPropose] = field(default_factory=list)
    candidats: list[Candidat] = field(default_factory=list)   # meilleure question de chaque branche proche
    explication: str = ""

    def en_dict(self) -> dict:
        return asdict(self)


def texte_pour_rattachement(d: DonneesDossier, q: dict) -> str:
    """Texte qui représente une question précédente : la question + l'essentiel des CR publiés qui y répondent.

    Court exprès : les modèles d'embeddings ne lisent que ~128 mots-clés (tokens).
    """
    morceaux = [q["texte"]]
    for c in d.crs_courants():
        if q["id"] in d.questions_du_cr(c):
            ct = c["contenu"]
            morceaux.append(premiere_phrase(ct.get("reponse_expert", ""), 200))
            morceaux += ct.get("recommandations", [])[:3]
            morceaux += ct.get("points_en_suspens", [])[:2]
    return " ".join(m for m in morceaux if m)


def scorer(texte: str, existantes: list[dict], encodeur: Encodeur, vecteur: list[float] | None = None) -> list[Candidat]:
    """Score chaque question existante face au texte.

    existantes : [{id, branche_id, texte, texte_rattachement?, embedding?}]. Les embeddings
    manquants sont calculés (sur texte_rattachement, sinon texte) et ajoutés aux dict.
    """
    if not existantes:
        return []
    manquants = [q for q in existantes if not q.get("embedding")]
    if manquants:
        vecs = encodeur.embed([q.get("texte_rattachement") or q["texte"] for q in manquants])
        for q, v in zip(manquants, vecs):
            q["embedding"] = v
    v = vecteur or encodeur.embed([texte])[0]
    return sorted(
        (Candidat(q["id"], q["branche_id"], q["texte"], round(cosinus(v, q["embedding"]), 4)) for q in existantes),
        key=lambda c: c.score, reverse=True,
    )


def decider(candidats: list[Candidat], seuil_nouvelle: float | None = None, marge_auto: float | None = None,
            nb_candidats: int = 3) -> Decision:
    s_n = config.SEUIL_NOUVELLE if seuil_nouvelle is None else seuil_nouvelle
    m_a = config.MARGE_AUTO if marge_auto is None else marge_auto

    par_branche: dict[int, Candidat] = {}
    for c in sorted(candidats, key=lambda c: c.score, reverse=True):
        par_branche.setdefault(c.branche_id, c)
    meilleurs = list(par_branche.values())
    top = [c for c in meilleurs[:nb_candidats] if c.score >= s_n] or meilleurs[:1]

    if not meilleurs or meilleurs[0].score < s_n:
        info = f" (meilleur score {meilleurs[0].score:.2f} < {s_n:.2f})" if meilleurs else ""
        return Decision("nouvelle_branche", None, None, [], top,
                        f"Aucune question précédente proche{info} : nouveau sujet, nouvelle branche.")

    best = meilleurs[0]
    concurrent = max(meilleurs[1].score if len(meilleurs) > 1 else 0.0, s_n)
    marge = round(best.score - concurrent, 4)
    # Autres branches nettement liées elles aussi → « voir aussi », proposé au HumAI.
    voir_aussi = [LienPropose(c.question_id, "voir_aussi", c.score, "propose")
                  for c in meilleurs[1:] if c.score - s_n >= m_a]

    if marge >= m_a:
        return Decision(
            "auto", best.branche_id, marge, [LienPropose(best.question_id, "suite", best.score, "accepte"), *voir_aussi],
            top,
            f"Suite nette de la question {best.question_id} « {_court(best.texte)} » (score {best.score:.2f}, "
            f"{marge:.2f} devant l'option suivante) : rattachée automatiquement à sa branche.",
        )

    # Doute : on propose le meilleur lien, et celui de la 2e branche si elle est presque aussi proche.
    liens = [LienPropose(best.question_id, "suite", best.score, "propose")]
    if len(meilleurs) > 1 and meilleurs[1].score >= s_n and best.score - meilleurs[1].score < m_a:
        liens.append(LienPropose(meilleurs[1].question_id, "suite", meilleurs[1].score, "propose"))
    liens += [l for l in voir_aussi if l.question_liee_id not in {x.question_liee_id for x in liens}]
    return Decision(
        "a_valider", None, marge, liens, top,
        f"Peut-être la suite de la question {best.question_id} « {_court(best.texte)} » (score {best.score:.2f}), "
        f"mais elle ne se détache pas assez ({marge:.2f} devant l'option suivante) : "
        "le HumAI choisit le rattachement ou ouvre une nouvelle branche.",
    )


def _court(texte: str, n: int = 60) -> str:
    return texte if len(texte) <= n else texte[: n - 1].rstrip() + "…"
