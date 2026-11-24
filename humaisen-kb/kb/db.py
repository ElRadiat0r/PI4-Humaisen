from __future__ import annotations

from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector

from . import config
from .embeddings import EmbeddingProvider, identifiant

SCHEMA = (Path(__file__).resolve().parent.parent / "db" / "schema.sql").read_text(encoding="utf-8")


class IndexIncompatible(RuntimeError):
    """L'index a été construit avec un autre modèle d'embeddings que celui configuré."""


def connexion() -> psycopg.Connection:
    conn = psycopg.connect(config.DATABASE_URL, autocommit=False)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def initialiser_schema(conn: psycopg.Connection, provider: EmbeddingProvider) -> None:
    """Crée les tables si besoin et vérifie que l'index correspond au modèle configuré.

    Le modèle (fournisseur, nom, dimension) est enregistré au premier usage dans
    knowledge_meta. Ensuite, toute tentative d'indexer ou de chercher avec un autre
    modèle est refusée : il faut réindexer avec --reset.
    """
    conn.execute(SCHEMA.replace("vector(384)", f"vector({provider.dim})"))
    attendu = identifiant(provider)
    enregistre = conn.execute(
        "SELECT valeur FROM knowledge_meta WHERE cle = 'embeddings'").fetchone()
    if enregistre is None:
        # Index créé avant l'ajout de knowledge_meta : on ne peut pas savoir avec quel modèle.
        deja_indexe = conn.execute("SELECT EXISTS (SELECT 1 FROM knowledge_chunk)").fetchone()[0]
        if deja_indexe:
            conn.rollback()
            raise IndexIncompatible(
                "L'index existant ne dit pas avec quel modèle il a été construit. "
                "Relancez l'indexation avec --reset.")
        conn.execute("INSERT INTO knowledge_meta (cle, valeur) VALUES ('embeddings', %s)", (attendu,))
    elif enregistre[0] != attendu:
        conn.rollback()
        raise IndexIncompatible(
            f"L'index a été construit avec « {enregistre[0]} » mais le module est configuré pour "
            f"« {attendu} ». Des vecteurs de modèles différents ne se comparent pas : "
            "relancez l'indexation avec --reset (et le même KB_EMBEDDING_PROVIDER).")
    conn.commit()


def reinitialiser(conn: psycopg.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS knowledge_chunk, knowledge_item, knowledge_meta CASCADE")
    conn.commit()
