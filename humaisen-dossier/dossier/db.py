from __future__ import annotations

from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from . import config

SCHEMA = (Path(__file__).resolve().parent.parent / "db" / "schema.sql").read_text(encoding="utf-8")

TABLES = ("journal_acces", "resume_dossier", "cr_question", "compte_rendu", "piece", "echange_question",
          "echange", "lien_question", "question", "branche", "intervenant", "dossier")


def connexion(url: str | None = None) -> psycopg.Connection:
    """Connexion qui renvoie les lignes sous forme de dict."""
    return psycopg.connect(url or config.DATABASE_URL, autocommit=False, row_factory=dict_row)


def initialiser_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


def reinitialiser(conn: psycopg.Connection) -> None:
    """Supprime les tables du module (et uniquement elles) puis les recrée."""
    conn.execute("DROP TABLE IF EXISTS " + ", ".join(TABLES) + " CASCADE")
    conn.commit()
    initialiser_schema(conn)
