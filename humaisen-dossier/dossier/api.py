"""API HTTP du Dossier Projet et du passage de relais (FastAPI).

Lancer :  uvicorn dossier.api:app --reload --port 8005
Doc interactive : http://localhost:8005/docs

Identité : le backend de l'autre équipe authentifie l'utilisateur et transmet
l'identifiant du HumAI dans l'en-tête `X-Humai-Id`. Chaque lecture vérifie ensuite
ses droits sur le dossier (dossier/droits.py).
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from . import depot
from . import droits as R
from .db import connexion, initialiser_schema
from .reprise import chronologie, construire_vue_reprise
from .rendu import schema_mermaid, vue_en_markdown


@asynccontextmanager
async def _cycle(app: FastAPI):
    with connexion() as c:
        initialiser_schema(c)
    yield


app = FastAPI(title="HUMAISEN – Dossier Projet et passage de relais", version="0.1", lifespan=_cycle)


def _executer(f, *args, **kwargs):
    """Ouvre une connexion, exécute, et traduit les erreurs métier en codes HTTP."""
    try:
        with connexion() as c:
            return f(c, *args, **kwargs)
    except R.AccesRefuse as e:
        raise HTTPException(403, str(e))
    except depot.Introuvable as e:
        raise HTTPException(404, str(e))
    except depot.Invalide as e:
        raise HTTPException(422, str(e))


def _lecture(dossier_id: str, humai_id: str):
    def f(c):
        d = depot.charger(c, dossier_id)
        return d, R.droits_de(d, humai_id)
    return _executer(f)


# --- schémas d'entrée -----------------------------------------------------------

class DossierIn(BaseModel):
    id: str
    client_id: str
    titre: str
    description: str
    referent: str
    nom_referent: str | None = None
    domaine: str | None = None
    consentement_reprise: bool = False


class IntervenantIn(BaseModel):
    humai_id: str
    role: Literal["referent", "reprise", "ponctuel"]
    ajoute_par: str
    nom_affiche: str | None = None
    branches: list[int] | None = None
    voir_transcripts: bool = False
    fin: datetime | None = None


class QuestionIn(BaseModel):
    texte: str
    posee_par: str
    titre_branche: str | None = Field(None, description="Titre si une nouvelle branche est créée")


class RattachementIn(BaseModel):
    par: str
    question_liee_id: int | None = Field(None, description="None = ouvrir une nouvelle branche")
    titre_nouvelle_branche: str | None = None


class DecisionLienIn(BaseModel):
    par: str
    accepter: bool


class ClotureIn(BaseModel):
    par: str
    motif: str


class BrancheIn(BaseModel):
    titre: str


class EchangeIn(BaseModel):
    humai_id: str
    debut: datetime
    question_ids: list[int]
    fin: datetime | None = None
    rendez_vous_id: str | None = None
    transcript_ref: str | None = None
    statut: Literal["prevu", "en_cours", "termine", "annule"] = "termine"


class PieceIn(BaseModel):
    nom: str
    stockage_ref: str
    ajoutee_par: str
    type_piece: str | None = None
    question_id: int | None = None
    echange_id: int | None = None
    visibilite: Literal["dossier", "restreinte"] = "dossier"
    partagee_avec: list[str] = []


class QuestionTraitee(BaseModel):
    question_id: int
    reponse: Literal["complete", "partielle"] = "complete"


class CompteRenduIn(BaseModel):
    """Format du CR envoyé par le module CR (personne 3a) : voir docs/contrat_cr.md."""
    id: int | None = None
    dossier_id: str
    echange_id: int
    version: int = 1
    remplace_cr_id: int | None = None
    statut: Literal["brouillon", "en_correction", "valide", "publie"]
    auteur_humai_id: str
    valide_par: str | None = None
    valide_le: datetime | None = None
    publie_le: datetime | None = None
    questions_traitees: list[QuestionTraitee]
    contenu: dict


# --- écriture -------------------------------------------------------------------

@app.post("/dossiers", status_code=201)
def route_creer_dossier(d: DossierIn):
    return _executer(depot.creer_dossier, **d.model_dump())


@app.post("/dossiers/{dossier_id}/intervenants", status_code=201)
def route_intervenant(dossier_id: str, i: IntervenantIn):
    return _executer(depot.ajouter_intervenant, dossier_id, **i.model_dump())


@app.post("/dossiers/{dossier_id}/questions", status_code=201)
def route_question(dossier_id: str, q: QuestionIn):
    """Ajoute une question et la rattache. `decision.mode` : auto | a_valider | nouvelle_branche."""
    return _executer(depot.poser_question, dossier_id, q.texte, q.posee_par, q.titre_branche)


@app.post("/questions/{question_id}/rattachement")
def route_rattachement(question_id: int, r: RattachementIn):
    """Le HumAI choisit le rattachement d'une question (ou corrige un rattachement automatique)."""
    return _executer(depot.decider_rattachement, question_id, r.par, r.question_liee_id, r.titre_nouvelle_branche)


@app.post("/liens/{lien_id}/decision")
def route_decision_lien(lien_id: int, dl: DecisionLienIn):
    _executer(depot.decider_lien, lien_id, dl.par, dl.accepter)
    return {"lien_id": lien_id, "statut": "accepte" if dl.accepter else "refuse"}


@app.post("/questions/{question_id}/cloture")
def route_cloture(question_id: int, c: ClotureIn):
    _executer(depot.cloturer_question, question_id, c.par, c.motif)
    return {"question_id": question_id, "statut": "close"}


@app.patch("/branches/{branche_id}")
def route_renommer(branche_id: int, b: BrancheIn):
    _executer(depot.renommer_branche, branche_id, b.titre)
    return {"branche_id": branche_id, "titre": b.titre}


@app.post("/dossiers/{dossier_id}/echanges", status_code=201)
def route_echange(dossier_id: str, e: EchangeIn):
    return {"echange_id": _executer(depot.ajouter_echange, dossier_id, **e.model_dump())}


@app.post("/dossiers/{dossier_id}/pieces", status_code=201)
def route_piece(dossier_id: str, p: PieceIn):
    return {"piece_id": _executer(depot.ajouter_piece, dossier_id, **p.model_dump())}


@app.put("/cr")
def route_ranger_cr(cr: CompteRenduIn):
    """Appelé par le module CR (3a) à chaque changement de statut d'un CR."""
    return _executer(depot.ranger_cr, cr.model_dump())


# --- lecture (filtrée par les droits du HumAI) ------------------------------------

@app.get("/dossiers/{dossier_id}/reprise")
def route_reprise(dossier_id: str, x_humai_id: str = Header(...), format: Literal["json", "markdown"] = "json"):
    """Vue de reprise : résumé, CR publiés, questions ouvertes, pièces, chronologie."""
    vue = _executer(depot.vue_reprise, dossier_id, x_humai_id)
    return PlainTextResponse(vue_en_markdown(vue), media_type="text/markdown") if format == "markdown" else vue


@app.get("/dossiers/{dossier_id}/questions-ouvertes")
def route_ouvertes(dossier_id: str, x_humai_id: str = Header(...)):
    d, dr = _lecture(dossier_id, x_humai_id)
    vue = construire_vue_reprise(d, dr)
    return {k: vue[k] for k in ("questions_ouvertes", "points_en_suspens", "rattachements_a_valider")}


@app.get("/dossiers/{dossier_id}/chronologie")
def route_chronologie(dossier_id: str, x_humai_id: str = Header(...)):
    d, dr = _lecture(dossier_id, x_humai_id)
    return chronologie(d, dr)


@app.get("/dossiers/{dossier_id}/schema", response_class=PlainTextResponse)
def route_schema(dossier_id: str, x_humai_id: str = Header(...)):
    """Schéma Mermaid du dossier (seulement ce que ce HumAI peut voir)."""
    d, dr = _lecture(dossier_id, x_humai_id)
    return schema_mermaid(d, dr)


@app.get("/dossiers/{dossier_id}/cr/{cr_id}")
def route_cr(dossier_id: str, cr_id: int, x_humai_id: str = Header(...)):
    d, dr = _lecture(dossier_id, x_humai_id)
    cr = d.cr(cr_id)
    if not cr:
        raise HTTPException(404, f"CR {cr_id} introuvable dans ce dossier.")
    if not R.voit_cr(dr, d, cr):
        raise HTTPException(403, "Ce CR n'est pas visible avec vos droits.")
    return {**cr, "questions": d.questions_du_cr(cr), "versions_precedentes": d.versions_precedentes(cr)}


@app.get("/dossiers/{dossier_id}/pieces/{piece_id}")
def route_piece_lire(dossier_id: str, piece_id: int, x_humai_id: str = Header(...)):
    d, dr = _lecture(dossier_id, x_humai_id)
    p = next((p for p in d.pieces if p["id"] == piece_id), None)
    if not p:
        raise HTTPException(404, f"Pièce {piece_id} introuvable dans ce dossier.")
    if not R.voit_piece(dr, d, p):
        raise HTTPException(403, "Cette pièce n'est pas visible avec vos droits.")
    return p
