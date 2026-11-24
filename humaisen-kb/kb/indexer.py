"""Indexation du corpus dans PostgreSQL + pgvector.

Usage :
    python -m kb.indexer corpus/ressources          # (ré)indexe les fichiers
    python -m kb.indexer corpus/ressources --reset  # repart d'une base vide
"""
from __future__ import annotations

import argparse
from pathlib import Path

import psycopg

from . import config
from .chunking import decouper, lire_ressource
from .db import connexion, initialiser_schema, reinitialiser
from .embeddings import EmbeddingProvider, get_provider, identifiant


def indexer_item(
    conn: psycopg.Connection,
    provider: EmbeddingProvider,
    *,
    type: str,
    titre: str,
    domaine: str,
    source: str,
    texte: str,
    statut: str = "propose",
    auteur: str | None = None,
    date_publication=None,
    url: str | None = None,
    approuve_par: str | None = None,
    origine_empreinte: str | None = None,
    fichier: str | None = None,
) -> int:
    """Crée (ou remplace, si `fichier` existe déjà) un item et ses morceaux. Retourne l'id."""
    if domaine not in config.DOMAINES:
        raise ValueError(
            f"Domaine inconnu « {domaine} » ({fichier or titre}). Domaines possibles, alignés sur la "
            f"qualification de la passerelle : {', '.join(config.DOMAINES)}.")
    if fichier:
        conn.execute("DELETE FROM knowledge_item WHERE fichier = %s", (fichier,))
    item_id = conn.execute(
        """INSERT INTO knowledge_item
           (type, titre, domaine, source, auteur, date_publication, url, statut,
            approuve_par, approuve_le, origine_empreinte, fichier)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,
                   CASE WHEN %s = 'approuve' THEN now() END, %s,%s)
           RETURNING id""",
        (type, titre, domaine, source, auteur, date_publication, url, statut,
         approuve_par, statut, origine_empreinte, fichier),
    ).fetchone()[0]

    morceaux = decouper(texte)
    # le titre est ajouté au texte embeddé pour donner le contexte, pas au contenu affiché
    vecteurs = provider.embed([f"{titre}\n{m}" for m in morceaux])
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO knowledge_chunk (item_id, position, contenu, embedding) VALUES (%s,%s,%s,%s)",
            [(item_id, i, m, v) for i, (m, v) in enumerate(zip(morceaux, vecteurs))],
        )
    return item_id


def indexer_dossier(dossier: Path, reset: bool = False) -> None:
    provider = get_provider()
    conn = connexion()
    if reset:
        reinitialiser(conn)
    initialiser_schema(conn, provider)

    fichiers = sorted(dossier.glob("*.md"))
    for f in fichiers:
        meta, texte = lire_ressource(f)
        statut = "approuve" if meta.get("approuve_par") else "propose"
        item_id = indexer_item(
            conn, provider,
            type="ressource",
            titre=meta["titre"], domaine=meta["domaine"], source=meta["source"],
            auteur=meta.get("auteur"), date_publication=meta.get("date"), url=meta.get("url"),
            approuve_par=meta.get("approuve_par"), statut=statut,
            texte=texte, fichier=f.name,
        )
        nb = conn.execute("SELECT count(*) FROM knowledge_chunk WHERE item_id=%s", (item_id,)).fetchone()[0]
        print(f"  [{statut:8}] {f.name} → item {item_id}, {nb} morceau(x)")
    conn.commit()
    print(f"{len(fichiers)} ressource(s) indexée(s) avec « {identifiant(provider)} ».")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dossier", type=Path)
    p.add_argument("--reset", action="store_true")
    a = p.parse_args()
    indexer_dossier(a.dossier, a.reset)
