from __future__ import annotations

from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector

from . import config

SCHEMA = (Path(__file__).resolve().parent.parent / "db" / "schema.sql").read_text(encoding="utf-8")


def connexion() -> psycopg.Connection:
    conn = psycopg.connect(config.DATABASE_URL, autocommit=False)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def initialiser_schema(conn: psycopg.Connection, dim: int) -> None:
    conn.execute(SCHEMA.replace("vector(384)", f"vector({dim})"))
    existant = conn.execute(
        "SELECT atttypmod FROM pg_attribute WHERE attrelid = 'knowledge_chunk'::regclass AND attname = 'embedding'"
    ).fetchone()
    if existant and existant[0] != dim:
        raise RuntimeError(
            f"La base contient des embeddings de dimension {existant[0]}, le fournisseur actuel produit {dim}. "
            "Relancez l'indexation avec --reset."
        )
    conn.commit()


def reinitialiser(conn: psycopg.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS knowledge_chunk, knowledge_item CASCADE")
    conn.commit()
