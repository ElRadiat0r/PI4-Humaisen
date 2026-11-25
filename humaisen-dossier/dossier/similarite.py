"""Embeddings pour le rattachement des questions.

On ne recode pas les embeddings : on réutilise ceux de la base de connaissances
(personne 4, humaisen-kb/kb/embeddings.py), avec le même choix de fournisseur
(KB_EMBEDDING_PROVIDER). Quand la passerelle IA (personne 2) sera prête, elle
sera branchée là-bas et ce module en profitera sans changement.
"""
from __future__ import annotations

import math
import sys
from functools import lru_cache
from typing import Protocol

from . import config


class Encodeur(Protocol):
    def embed(self, textes: list[str]) -> list[list[float]]: ...


def get_encodeur(nom: str | None = None) -> Encodeur:
    if str(config.KB_CHEMIN) not in sys.path:
        sys.path.insert(0, str(config.KB_CHEMIN))
    try:
        from kb import embeddings
    except ImportError as e:  # pragma: no cover - dépend de l'installation
        raise RuntimeError(
            f"Module humaisen-kb introuvable dans {config.KB_CHEMIN} "
            "(variable DOSSIER_KB_CHEMIN) : il fournit les embeddings."
        ) from e
    nom = nom or config.EMBEDDING_PROVIDER
    if nom == "local":
        return _local(config.MODELE_LOCAL)
    return embeddings.get_provider(nom)


@lru_cache(maxsize=2)
def _local(modele: str) -> Encodeur:
    from kb.embeddings import LocalSentenceTransformer
    return LocalSentenceTransformer(modele)


def cosinus(a: list[float], b: list[float]) -> float:
    num = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return num / (na * nb) if na and nb else 0.0
