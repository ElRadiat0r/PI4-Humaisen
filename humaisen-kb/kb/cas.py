"""Cycle de vie des cas anonymisés : proposé → approuvé (par un humain) → retiré si besoin.

Usage :
    python -m kb.cas proposer data/dossiers_fictifs.json
    python -m kb.cas approuver 12 --par "admin@humaisen.fr"
    python -m kb.cas retirer DOSSIER-2026-001
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import psycopg

from .anonymizer import ConsentementManquant, empreinte_dossier, preparer_cas
from .db import connexion, initialiser_schema
from .embeddings import get_provider
from .indexer import indexer_item


def proposer_cas(conn: psycopg.Connection, dossier: dict) -> dict:
    """Anonymise le dossier et l'ajoute au statut 'propose' (non cherchable)."""
    cas = preparer_cas(dossier)  # lève ConsentementManquant si pas de consentement
    item_id = indexer_item(
        conn, get_provider(), type="cas_anonymise", statut="propose",
        titre=cas["titre"], domaine=cas["domaine"], source=cas["source"], texte=cas["texte"],
        origine_empreinte=cas["origine_empreinte"],
    )
    conn.commit()
    return {"item_id": item_id, "statut": "propose", "texte": cas["texte"],
            "entites_masquees": cas["entites_masquees"]}


def approuver_item(conn: psycopg.Connection, item_id: int, par: str) -> None:
    n = conn.execute(
        "UPDATE knowledge_item SET statut='approuve', approuve_par=%s, approuve_le=now() "
        "WHERE id=%s AND statut='propose'", (par, item_id)).rowcount
    conn.commit()
    if not n:
        raise ValueError(f"Item {item_id} introuvable ou pas au statut 'propose'.")


def retirer_cas(conn: psycopg.Connection, dossier_id: str) -> int:
    """Supprime définitivement les cas issus d'un dossier (retrait du consentement, droit à l'effacement)."""
    n = conn.execute("DELETE FROM knowledge_item WHERE origine_empreinte=%s",
                     (empreinte_dossier(dossier_id),)).rowcount
    conn.commit()
    return n


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sp = p.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("proposer"); a.add_argument("fichier", type=Path)
    b = sp.add_parser("approuver"); b.add_argument("item_id", type=int); b.add_argument("--par", required=True)
    c = sp.add_parser("retirer"); c.add_argument("dossier_id")
    args = p.parse_args()

    conn = connexion()
    initialiser_schema(conn, get_provider().dim)
    if args.cmd == "proposer":
        for d in json.loads(args.fichier.read_text(encoding="utf-8")):
            try:
                r = proposer_cas(conn, d)
                print(f"[proposé] {d['id']} → item {r['item_id']} | masqué : {r['entites_masquees']}")
                print("   " + r["texte"][:300].replace("\n", " ") + "…")
            except ConsentementManquant as e:
                print(f"[refusé ] {e}")
    elif args.cmd == "approuver":
        approuver_item(conn, args.item_id, args.par)
        print(f"Item {args.item_id} approuvé par {args.par}.")
    else:
        print(f"{retirer_cas(conn, args.dossier_id)} cas supprimé(s).")
