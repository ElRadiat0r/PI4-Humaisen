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

from . import config
from .db import connexion, initialiser_schema
from .embeddings import get_provider

Mode = Literal["hybride", "semantique", "mots_cles"]
RRF_K = 60  # constante classique de la fusion Reciprocal Rank Fusion
_index_verifie = False


def _verifier_index(conn: psycopg.Connection) -> None:
    """Une fois par processus : l'index a-t-il été construit avec le modèle configuré ?"""
    global _index_verifie
    if not _index_verifie:
        initialiser_schema(conn, get_provider())  # lève IndexIncompatible sinon
        _index_verifie = True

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
    requete = (requete or "").strip()[: config.REQUETE_MAX_CHARS]
    if not requete or k <= 0:
        return []  # la passerelle refuse les textes vides
    if domaine in (None, "", config.DOMAINE_INDETERMINE):
        domaine = None  # qualification incertaine : on cherche dans tout le corpus
    own = conn is None
    conn = conn or connexion()
    _verifier_index(conn)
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


def _borner(texte: str) -> str:
    texte = (texte or "").strip()
    return texte if len(texte) <= config.EXTRAIT_MAX_CHARS else texte[: config.EXTRAIT_MAX_CHARS - 1] + "…"


def contexte_pour_cr(dossier: dict, k: int = 5, similarite_min: float = 0.0) -> dict:
    """Prépare le contexte du brouillon de CR en séparant dossier client et corpus.

    dossier = {
        "id": "DOSSIER-2026-042", "description": "...",
        "domaine": "finance_pme" | "indetermine" | None,          (optionnel)
        "pieces": [{"nom": "bilan_2025.pdf", "texte": "..."}],   (optionnel, texte déjà extrait)
        "transcript": "..."                                       (optionnel)
    }

    Le résultat respecte les limites de DemandeCR (passerelle, personne 2) :
    au plus 16 extraits du dossier et 12 du corpus, 16 000 caractères par extrait.
    Le transcript sert à orienter la recherche mais n'est PAS recopié dans "dossier" :
    la passerelle le reçoit dans son propre champ (voir demande_cr), il serait sinon en double.
    Les pièces doivent déjà être filtrées selon les droits (module dossier, personne 3b).
    """
    elements = [("description du besoin", dossier["description"])]
    elements += [(f"pièce : {p['nom']}", p.get("texte", "")) for p in dossier.get("pieces", [])]
    elements_dossier = [{
        "origine": "dossier", "extrait": _borner(texte),
        "source": {"dossier_id": dossier.get("id"), "element": element},
    } for element, texte in elements if (texte or "").strip()][: config.MAX_EXTRAITS_DOSSIER]

    requete = dossier["description"]
    if dossier.get("transcript"):
        requete += "\n" + dossier["transcript"][:2000]
    corpus = search(requete, k=min(k, config.MAX_EXTRAITS_CORPUS),
                    domaine=dossier.get("domaine"), similarite_min=similarite_min)
    for r in corpus:
        r["extrait"] = _borner(r["extrait"])
    return {"dossier": elements_dossier, "corpus": corpus}


def demande_cr(dossier: dict, consultation_id: str, question: str, transcript: str, k: int = 5,
               similarite_min: float = 0.0) -> dict:
    """Corps prêt à envoyer à la passerelle : POST /v1/brouillons (DemandeCR, personne 2).

    La passerelle numérote ensuite T1 (transcript), D1, D2… (dossier) et C1, C2… (corpus)
    et renvoie dans "references" la source exacte de chaque identifiant cité par le brouillon.
    """
    ctx = contexte_pour_cr({**dossier, "transcript": transcript}, k=k, similarite_min=similarite_min)
    return {
        "dossier_id": dossier["id"],
        "consultation_id": consultation_id,
        "question": question.strip()[:1200],
        "transcript": transcript,
        "dossier": ctx["dossier"],
        "corpus": ctx["corpus"],
    }
