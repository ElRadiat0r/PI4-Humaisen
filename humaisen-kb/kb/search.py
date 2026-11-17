"""Recherche dans le corpus approuvé, avec la source toujours renvoyée.

Format d'un résultat (contrat avec la personne 3 et l'équipe plateforme) :
{
    "origine": "corpus",                 # "corpus" ou "dossier" : jamais mélangés
    "type": "ressource" | "cas_anonymise",
    "extrait": "texte du morceau",
    "score": 0.031,                      # score de classement (fusion RRF)
    "similarite": 0.74,                  # similarité cosinus sémantique (0 à 1)
    "source": {"item_id", "chunk_id", "titre", "source", "auteur", "date", "url", "domaine"}
}
"""
from __future__ import annotations

from typing import Literal

import numpy as np
import psycopg

from .db import connexion
from .embeddings import get_provider

Mode = Literal["hybride", "semantique", "mots_cles"]
RRF_K = 60  # constante classique de la fusion Reciprocal Rank Fusion

_SEM = """
sem AS (
  SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> %(v)s) AS r
  FROM knowledge_chunk c JOIN knowledge_item i ON i.id = c.item_id
  WHERE i.statut = 'approuve' AND (%(dom)s::text IS NULL OR i.domaine = %(dom)s)
  ORDER BY c.embedding <=> %(v)s
  LIMIT %(n)s
)"""

# Requête en OU sur les mots (une description de dossier est longue : un ET ne trouverait rien).
_KW = """
kw AS (
  SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q.tq) DESC) AS r
  FROM knowledge_chunk c JOIN knowledge_item i ON i.id = c.item_id,
       (SELECT NULLIF(replace(plainto_tsquery('french', %(q)s)::text, '&', '|'), '')::tsquery AS tq) q
  WHERE i.statut = 'approuve' AND (%(dom)s::text IS NULL OR i.domaine = %(dom)s)
    AND q.tq IS NOT NULL AND c.tsv @@ q.tq
  ORDER BY ts_rank_cd(c.tsv, q.tq) DESC
  LIMIT %(n)s
)"""


def search(
    requete: str,
    k: int = 5,
    domaine: str | None = None,
    mode: Mode = "hybride",
    un_par_item: bool = True,
    similarite_min: float = 0.0,
    conn: psycopg.Connection | None = None,
) -> list[dict]:
    """Retourne les k extraits les plus pertinents du corpus approuvé."""
    own = conn is None
    conn = conn or connexion()
    v = np.array(get_provider().embed([requete])[0], dtype=np.float32)

    ctes, branches = [], []
    if mode in ("hybride", "semantique"):
        ctes.append(_SEM)
        branches.append("SELECT id, r FROM sem")
    if mode in ("hybride", "mots_cles"):
        ctes.append(_KW)
        branches.append("SELECT id, r FROM kw")

    sql = f"""
    WITH {",".join(ctes)},
    fus AS (
      SELECT id, sum(1.0 / ({RRF_K} + r)) AS score
      FROM ({" UNION ALL ".join(branches)}) u GROUP BY id
    )
    SELECT c.id, c.contenu, f.score, 1 - (c.embedding <=> %(v)s) AS similarite,
           i.id, i.type, i.titre, i.source, i.auteur, i.date_publication, i.url, i.domaine
    FROM fus f
    JOIN knowledge_chunk c ON c.id = f.id
    JOIN knowledge_item i ON i.id = c.item_id
    ORDER BY f.score DESC
    """
    lignes = conn.execute(sql, {"v": v, "q": requete, "dom": domaine, "n": max(20, 4 * k)}).fetchall()
    if own:
        conn.close()

    resultats, vus = [], set()
    for (chunk_id, contenu, score, sim, item_id, typ, titre, source, auteur, date, url, dom) in lignes:
        if sim < similarite_min or (un_par_item and item_id in vus):
            continue
        vus.add(item_id)
        resultats.append({
            "origine": "corpus",
            "type": typ,
            "extrait": contenu,
            "score": round(float(score), 5),
            "similarite": round(float(sim), 4),
            "source": {
                "item_id": item_id, "chunk_id": chunk_id, "titre": titre, "source": source,
                "auteur": auteur, "date": date.isoformat() if date else None, "url": url, "domaine": dom,
            },
        })
        if len(resultats) == k:
            break
    return resultats


def contexte_pour_cr(dossier: dict, k: int = 5, similarite_min: float = 0.0) -> dict:
    """Prépare le contexte du brouillon de CR en séparant dossier client et corpus.

    dossier = {
        "id": "...", "description": "...", "domaine": "finance_pme" (optionnel),
        "pieces": [{"nom": "bilan_2025.pdf", "texte": "..."}],   (optionnel)
        "transcript": "..."                                       (optionnel)
    }
    """
    elements_dossier = [{
        "origine": "dossier", "extrait": dossier["description"],
        "source": {"dossier_id": dossier.get("id"), "element": "description du besoin"},
    }]
    for p in dossier.get("pieces", []):
        elements_dossier.append({
            "origine": "dossier", "extrait": p["texte"],
            "source": {"dossier_id": dossier.get("id"), "element": f"pièce : {p['nom']}"},
        })
    if dossier.get("transcript"):
        elements_dossier.append({
            "origine": "dossier", "extrait": dossier["transcript"],
            "source": {"dossier_id": dossier.get("id"), "element": "transcript de la consultation"},
        })

    requete = dossier["description"]
    if dossier.get("transcript"):
        requete += "\n" + dossier["transcript"][:2000]
    return {
        "dossier": elements_dossier,
        "corpus": search(requete, k=k, domaine=dossier.get("domaine"), similarite_min=similarite_min),
    }
