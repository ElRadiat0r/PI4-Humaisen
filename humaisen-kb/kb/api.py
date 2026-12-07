"""API HTTP de la base de connaissances (FastAPI).

Lancer :  uvicorn kb.api:app --reload --port 8004
Doc interactive : http://localhost:8004/docs

Le backend Django de l'autre équipe peut appeler ces routes, ou importer
directement les fonctions Python (kb.search.search, kb.anonymizer.anonymiser…).
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .anonymizer import ConsentementManquant, anonymiser
from .cas import approuver_item, proposer_cas, retirer_cas
from .db import IndexIncompatible, connexion, initialiser_schema
from .embeddings import get_provider
from .search import contexte_pour_cr, demande_cr, search

app = FastAPI(title="HUMAISEN – Base de connaissances", version="0.1")


@app.on_event("startup")
def _init():
    with connexion() as c:
        initialiser_schema(c, get_provider())


@app.exception_handler(IndexIncompatible)
async def _index_incompatible(requete, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=409, content={"detail": str(exc)})


class Recherche(BaseModel):
    requete: str
    k: int = 5
    domaine: str | None = None
    mode: str = Field("hybride", pattern="^(hybride|semantique|mots_cles)$")
    similarite_min: float = 0.0


class Piece(BaseModel):
    nom: str
    texte: str


class Dossier(BaseModel):
    id: str
    description: str
    domaine: str | None = None
    pieces: list[Piece] = []
    transcript: str | None = None


class PourBrouillon(BaseModel):
    dossier: Dossier
    consultation_id: str
    question: str
    transcript: str
    k: int = 5


class TexteAAnonymiser(BaseModel):
    texte: str
    noms_connus: list[str] = []
    garder_lieux: bool = False


class DossierCas(BaseModel):
    id: str
    domaine: str
    titre: str
    texte: str
    consentement_reutilisation: bool
    noms_connus: list[str] = []


class Approbation(BaseModel):
    par: str


@app.post("/recherche")
def route_recherche(r: Recherche):
    return search(r.requete, k=r.k, domaine=r.domaine, mode=r.mode, similarite_min=r.similarite_min)


@app.post("/contexte")
def route_contexte(d: Dossier, k: int = 5):
    """Contexte pour le brouillon de CR (personne 3) : {"dossier": [...], "corpus": [...]}."""
    return contexte_pour_cr(d.model_dump(), k=k)


@app.post("/demande-cr")
def route_demande_cr(d: PourBrouillon):
    """Corps prêt pour POST /v1/brouillons de la passerelle (personne 2)."""
    return demande_cr(d.dossier.model_dump(), d.consultation_id, d.question, d.transcript, k=d.k)


@app.post("/anonymiser")
def route_anonymiser(t: TexteAAnonymiser):
    return anonymiser(t.texte, noms_connus=t.noms_connus, garder_lieux=t.garder_lieux).rapport()


@app.post("/cas", status_code=201)
def route_proposer_cas(d: DossierCas):
    try:
        with connexion() as c:
            return proposer_cas(c, d.model_dump())
    except ConsentementManquant as e:
        raise HTTPException(403, str(e))
    except ValueError as e:  # domaine inconnu
        raise HTTPException(422, str(e))


@app.post("/items/{item_id}/approuver")
def route_approuver(item_id: int, a: Approbation):
    try:
        with connexion() as c:
            approuver_item(c, item_id, a.par)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return {"item_id": item_id, "statut": "approuve"}


@app.delete("/cas/{dossier_id}")
def route_retirer(dossier_id: str):
    with connexion() as c:
        return {"supprimes": retirer_cas(c, dossier_id)}
