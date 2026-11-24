from contextlib import asynccontextmanager
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Config
from .fournisseurs import Incident
from .schemas import Decision, Demande, DemandeCR, Id, Orientation, Textes
from .service import MAX_AUDIO, Passerelle


def creer_app(passerelle=None):
    ia = passerelle or Passerelle(Config.env())

    @asynccontextmanager
    async def duree_de_vie(app):
        yield
        ia.fermer()

    app = FastAPI(title="HUMAISEN – Passerelle IA", version="1.0", lifespan=duree_de_vie)
    jeton = HTTPBearer(auto_error=False)

    def verifier_auth(identifiants, attendu):
        if identifiants is None:
            raise HTTPException(401, "Jeton de service requis", headers={"WWW-Authenticate": "Bearer"})
        if not compare_digest(identifiants.credentials.encode(), attendu.encode()):
            raise HTTPException(403, "Droits insuffisants")

    def service(auth: Annotated[HTTPAuthorizationCredentials | None, Depends(jeton)]):
        verifier_auth(auth, ia.config.service_token)

    def admin(auth: Annotated[HTTPAuthorizationCredentials | None, Depends(jeton)]):
        verifier_auth(auth, ia.config.admin_token)

    prive, reserve = [Depends(service)], [Depends(admin)]

    @app.exception_handler(Incident)
    async def incident(requete, exc):
        return JSONResponse({"detail": exc.code}, status_code=exc.http)

    @app.get("/sante")
    def sante():
        return {"statut": "ok", "fournisseur": ia.config.fournisseur}

    @app.post("/v1/qualifications", response_model=Orientation, dependencies=prive)
    def qualifier(demande: Demande):
        return ia.qualifier(demande)

    @app.get("/v1/qualifications/{dossier_id}/{demande_id}", response_model=Orientation, dependencies=prive)
    def retrouver(dossier_id: Id, demande_id: Id):
        return ia.stock.obtenir(dossier_id, demande_id)

    @app.get("/v1/revues", response_model=list[Orientation], dependencies=reserve)
    def revues(limite: Annotated[int, Query(ge=1, le=100)] = 50,
               decalage: Annotated[int, Query(ge=0)] = 0):
        return ia.stock.revues(limite, decalage)

    @app.post("/v1/revues/{dossier_id}/{demande_id}", response_model=Orientation, dependencies=reserve)
    def decider(dossier_id: Id, demande_id: Id, decision: Decision):
        return ia.stock.decider(dossier_id, demande_id, decision)

    @app.post("/v1/transcriptions", dependencies=prive)
    def transcrire(dossier_id: Annotated[Id, Form()], consultation_id: Annotated[Id, Form()],
                   consentement: Annotated[bool, Form()], audio: Annotated[UploadFile, File()],
                   langue: Annotated[str, Form(pattern=r"^[a-z]{2}$")] = "fr"):
        if not consentement:
            raise Incident("consentement_requis", 403)
        return ia.transcrire(dossier_id, consultation_id, consentement, audio.file.read(MAX_AUDIO+1), langue)

    @app.post("/v1/brouillons", dependencies=prive)
    def brouillon(demande: DemandeCR):
        return ia.brouillon(demande)

    @app.get("/v1/embeddings/info", dependencies=prive)
    def info_embeddings():
        return {"fournisseur": ia.config.fournisseur, "modele": ia.config.embedding, "dimension": ia.config.dimension}

    @app.post("/v1/embeddings", dependencies=prive)
    def encoder(requete: Textes):
        return ia.encoder(requete.textes)

    @app.get("/v1/mesures", dependencies=reserve)
    def mesures():
        return ia.stock.mesures()

    @app.get("/v1/mesures/{appel_id}", dependencies=reserve)
    def mesure(appel_id: Id):
        return ia.stock.mesure(appel_id)

    return app
