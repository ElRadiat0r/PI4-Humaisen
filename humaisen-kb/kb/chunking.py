"""Lecture des fichiers du corpus et découpage en morceaux."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from . import config


def lire_ressource(chemin: Path) -> tuple[dict, str]:
    """Lit un fichier Markdown avec un en-tête YAML (--- ... ---)."""
    brut = chemin.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", brut, re.S)
    if not m:
        raise ValueError(f"{chemin} : en-tête YAML manquant")
    meta = yaml.safe_load(m.group(1)) or {}
    for champ in ("titre", "domaine", "source"):
        if not meta.get(champ):
            raise ValueError(f"{chemin} : champ obligatoire manquant : {champ}")
    return meta, m.group(2).strip()


def _phrases(paragraphe: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.!?])\s+", paragraphe) if p]


def decouper(texte: str, max_chars: int = config.CHUNK_MAX_CHARS) -> list[str]:
    """Regroupe les paragraphes jusqu'à max_chars. Un titre Markdown démarre un nouveau morceau."""
    paragraphes = [p.strip() for p in re.split(r"\n\s*\n", texte) if p.strip()]
    morceaux: list[str] = []
    courant = ""
    titre_courant = ""

    def pousser():
        nonlocal courant
        if courant.strip():
            morceaux.append(courant.strip())
        courant = ""

    for p in paragraphes:
        if p.startswith("#"):
            pousser()
            titre_courant = p.lstrip("# ").strip()
            courant = titre_courant + "\n"
            continue
        unites = [p] if len(p) <= max_chars else _phrases(p)
        for u in unites:
            if len(courant) + len(u) > max_chars and courant.strip() and courant.strip() != titre_courant:
                pousser()
                # on rappelle le titre de section pour garder le contexte
                courant = (titre_courant + "\n") if titre_courant else ""
            courant += u + "\n"
    pousser()
    return [m for m in morceaux if m != titre_courant]
