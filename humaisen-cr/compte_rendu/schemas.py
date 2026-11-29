"""Contrats contrôlés à l'entrée du module ; aucun appel réseau ici."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Texte = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16000)]
Court = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
Identifiant = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,100}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Segment(BaseModel):
    # P1 autorise l'ajout de champs dans le contrat v1.
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)
    id: int = Field(ge=0, strict=True)
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    speaker: Literal["client", "humai", "unknown"]
    text: str
    recording_part: int | None = Field(default=None, ge=1)
    recording_offset_s: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def intervalle(self):
        if self.end < self.start:
            raise ValueError("La fin du segment précède son début.")
        return self


class Transcript(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)
    schema_version: Literal[1]
    consultation_id: UUID
    appointment_id: UUID
    project_id: UUID
    version: int = Field(ge=1, strict=True)
    language: str | None
    duration_s: float = Field(ge=0)
    stt_provider: str
    stt_model: str
    created_at: datetime
    segments: list[Segment] = Field(min_length=1, max_length=10000)
    full_text: Annotated[str, StringConstraints(min_length=1, max_length=100000)]

    @model_validator(mode="after")
    def coherence(self):
        if self.created_at.tzinfo is None:
            raise ValueError("La date du transcript doit préciser son fuseau.")
        if [s.id for s in self.segments] != list(range(len(self.segments))):
            raise ValueError("Les segments doivent être numérotés dans l'ordre.")
        if [s.start for s in self.segments] != sorted(s.start for s in self.segments):
            raise ValueError("Les segments doivent suivre l'ordre temporel.")
        if max(s.end for s in self.segments) > self.duration_s + 0.02:
            raise ValueError("Un segment dépasse la durée du transcript.")
        if self.full_text != " ".join(s.text for s in self.segments):
            raise ValueError("Le texte complet ne correspond pas aux segments.")
        if len(self.texte_attribue()) > 100000:
            raise ValueError("Le transcript attribué dépasse la limite de la passerelle (100000 caractères).")
        return self

    def texte_attribue(self):
        noms = {"client": "Client", "humai": "HumAI", "unknown": "Locuteur inconnu"}
        return "\n".join(f"{noms[s.speaker]} : {s.text}" for s in self.segments)


class Etape(Strict):
    action: Court
    qui: Court | None = None
    echeance: Court | None = None


class Contenu(Strict):
    contexte: Texte
    question: Court
    reponse_expert: Texte
    recommandations: list[Court] = Field(max_length=16)
    prochaines_etapes: list[Etape] = Field(max_length=16)
    points_en_suspens: list[Court] = Field(max_length=16)
    sources: list[Identifiant] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def sources_uniques(self):
        if len(set(self.sources)) != len(self.sources) or "T1" not in self.sources:
            raise ValueError("Citer le transcript T1 et ne pas répéter les sources.")
        return self


class QuestionTraitee(Strict):
    question_id: int = Field(gt=0)
    reponse: Literal["complete", "partielle"] = "partielle"


class Extrait(Strict):
    origine: Literal["dossier", "corpus"]
    extrait: Texte
    source: dict
    type: str | None = None
    score: float | None = None
    similarite: float | None = None


class Contexte(Strict):
    dossier: list[Extrait] = Field(max_length=16)
    corpus: list[Extrait] = Field(max_length=12)

    def verifier_dossier(self, dossier_id):
        for e in self.dossier:
            if e.origine != "dossier" or e.source.get("dossier_id") != dossier_id or not e.source.get("element"):
                raise ValueError("Contexte privé provenant d'un autre dossier ou sans référence.")
        for e in self.corpus:
            if e.origine != "corpus" or not all(e.source.get(k) for k in ("item_id", "chunk_id", "titre")):
                raise ValueError("Référence du corpus incomplète.")
        return self


class BrouillonIA(Strict):
    contexte: Texte
    question: Court
    reponse_expert: Texte
    recommandations: list[Court] = Field(max_length=16)
    prochaines_etapes: list[Court] = Field(max_length=16)
    sources: list[Identifiant] = Field(min_length=1, max_length=30)


class Trace(Strict):
    appel_id: Identifiant
    fournisseur: str
    modele: str
    prompt_version: str | None


class ReponseIA(Strict):
    dossier_id: Identifiant
    consultation_id: Identifiant
    statut: Literal["brouillon_ia"]
    brouillon: BrouillonIA
    references: dict[str, dict]
    trace: Trace


def empreinte(document):
    """Empreinte stable du document : détecte une modification sans recopier le transcript."""
    return hashlib.sha256(json.dumps(document, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def convertir_brouillon(reponse, transcript: Transcript, contexte: Contexte, dossier_id: str):
    """Adapte P2 vers le contenu P3b, sans inventer de responsable ni de date."""
    ia = ReponseIA.model_validate(reponse)
    if ia.dossier_id != dossier_id or ia.consultation_id != str(transcript.consultation_id):
        raise ValueError("La passerelle a répondu pour une autre consultation.")
    contexte.verifier_dossier(dossier_id)
    refs = {"T1": {"origine": "dossier", "dossier_id": dossier_id,
                   "consultation_id": str(transcript.consultation_id), "element": "transcript"}}
    extraits = {}
    for prefixe, elements in (("D", contexte.dossier), ("C", contexte.corpus)):
        for numero, e in enumerate(elements, 1):
            cle = f"{prefixe}{numero}"
            refs[cle] = {"origine": e.origine, "source": e.source}
            extraits[cle] = e.extrait
    contenu = Contenu.model_validate({
        **ia.brouillon.model_dump(), "points_en_suspens": [],
        "prochaines_etapes": [{"action": e} for e in ia.brouillon.prochaines_etapes],
    })
    if set(ia.references) != set(contenu.sources):
        raise ValueError("Les références ne correspondent pas aux sources citées.")
    sources = {}
    for cle in contenu.sources:
        if cle not in refs or ia.references[cle] != refs[cle]:
            raise ValueError("Une source a été inventée ou modifiée par la passerelle.")
        sources[cle] = {"reference": cle, **refs[cle]}
        if cle == "T1":
            sources[cle].update(version=transcript.version,
                                empreinte=empreinte(transcript.model_dump(mode="json")),
                                segments=[s.model_dump(exclude={"text"}) for s in transcript.segments])
        else:
            sources[cle]["extrait"] = extraits[cle]
    return contenu.model_dump(), sources, ia.trace.model_dump()
