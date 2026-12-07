"""Calcul des embeddings.

Point d'entrée unique : get_provider().embed(textes).
La configuration KB_EMBEDDING_PROVIDER=passerelle active le client de l'équipe IA.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import unicodedata
from functools import lru_cache
from typing import Protocol

from . import config


class EmbeddingProvider(Protocol):
    name: str
    dim: int

    def embed(self, textes: list[str]) -> list[list[float]]: ...


class LocalSentenceTransformer:
    """Modèle multilingue local : gratuit, aucune donnée ne sort de la machine."""

    name = "local"

    def __init__(self, model_name: str = config.LOCAL_MODEL):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.model = SentenceTransformer(model_name)
        self.dim = self.model.get_sentence_embedding_dimension()

    def embed(self, textes: list[str]) -> list[list[float]]:
        vecs = self.model.encode(textes, normalize_embeddings=True, show_progress_bar=False)
        return [v.tolist() for v in vecs]


class MistralEmbeddings:
    name = "mistral"
    dim = 1024

    def __init__(self, api_key: str | None = None, model: str = "mistral-embed"):
        self.api_key = api_key or os.environ["MISTRAL_API_KEY"]
        self.model = model

    def embed(self, textes: list[str]) -> list[list[float]]:
        import httpx

        r = httpx.post(
            "https://api.mistral.ai/v1/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "input": textes},
            timeout=60,
        )
        r.raise_for_status()
        return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]


class HashingEmbeddings:
    """Embeddings 'sac de mots' hachés. Aucun modèle à télécharger.

    Uniquement pour tester la chaîne hors ligne : ne capte pas le sens
    (synonymes, reformulations). Ne pas utiliser pour la démo.
    """

    name = "hashing"
    dim = 384

    @staticmethod
    def _tokens(texte: str) -> list[str]:
        t = unicodedata.normalize("NFKD", texte.lower())
        t = "".join(c for c in t if not unicodedata.combining(c))
        mots = [m for m in re.findall(r"[a-z0-9]+", t) if len(m) > 2]
        # racine grossière : on coupe à 6 lettres pour rapprocher pluriels/conjugaisons
        return [m[:6] for m in mots]

    def embed(self, textes: list[str]) -> list[list[float]]:
        out = []
        for texte in textes:
            v = [0.0] * self.dim
            for tok in self._tokens(texte):
                h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
                v[h % self.dim] += 1.0 if (h >> 8) % 2 else -1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out


def identifiant(provider: EmbeddingProvider) -> str:
    """Identité complète des vecteurs : fournisseur, modèle et dimension.

    Deux modèles de même dimension produisent des vecteurs incomparables
    (ex. « hachage-v1 » de la passerelle en démo et MiniLM en local, tous deux en 384) :
    la dimension seule ne suffit pas à détecter un changement de modèle.
    """
    modele = (getattr(provider, "modele", None) or getattr(provider, "model_name", None)
              or getattr(provider, "model", None))
    if not isinstance(modele, str):
        modele = "-"
    fournisseur = getattr(provider, "fournisseur", None) or "-"
    return f"{provider.name}|{fournisseur}|{modele}|{provider.dim}"


@lru_cache(maxsize=1)
def get_provider(name: str | None = None) -> EmbeddingProvider:
    name = name or config.EMBEDDING_PROVIDER
    if name == "passerelle":
        from .gateway_embeddings import GatewayEmbeddings

        return GatewayEmbeddings()
    if name == "local":
        return LocalSentenceTransformer()
    if name == "mistral":
        return MistralEmbeddings()
    if name == "hashing":
        return HashingEmbeddings()
    raise ValueError(f"Fournisseur d'embeddings inconnu : {name}")
