from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Id = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_.-]{1,100}$")]
Texte = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16000)]
Court = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
Domaine = Literal["finance_pme", "creation_entreprise", "rh_management", "indetermine"]
Urgence = Literal["normale", "prioritaire", "immediate", "indeterminee"]
Niveau = Literal["generaliste", "confirme", "specialiste", "indetermine"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Demande(Strict):
    dossier_id: Id
    demande_id: Id
    description: Texte
    contexte: Annotated[str, StringConstraints(strip_whitespace=True, max_length=8000)] = ""


class Etiquettes(Strict):
    domaine: Domaine
    urgence: Urgence
    niveau_expert: Niveau

    def incompletes(self):
        return (self.domaine == "indetermine" or self.urgence == "indeterminee"
                or self.niveau_expert == "indetermine")


class Qualification(Etiquettes):
    confiance: float = Field(ge=0, le=1)
    justification: Court


class Decision(Etiquettes):
    agent_id: Id
    motif: Court

    @model_validator(mode="after")
    def champs_exploitables(self):
        if self.incompletes():
            raise ValueError("Les trois champs doivent être renseignés pour le matching.")
        return self


class ExtraitDossier(Strict):
    origine: Literal["dossier"]
    extrait: Texte
    source: dict


class ExtraitCorpus(Strict):
    origine: Literal["corpus"]
    extrait: Texte
    source: dict
    type: str | None = None
    score: float | None = None
    similarite: float | None = None


class DemandeCR(Strict):
    dossier_id: Id
    consultation_id: Id
    question: Court
    transcript: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100000)]
    dossier: list[ExtraitDossier] = Field(default_factory=list, max_length=16)
    corpus: list[ExtraitCorpus] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def provenance(self):
        for item in self.dossier:
            if item.source.get("dossier_id") != self.dossier_id or not item.source.get("element"):
                raise ValueError("Chaque extrait privé doit provenir du dossier demandé.")
        for item in self.corpus:
            if not all(item.source.get(k) for k in ("item_id", "chunk_id", "titre")):
                raise ValueError("La référence du corpus doit indiquer item_id, chunk_id et titre.")
        return self


class Brouillon(Strict):
    contexte: Texte
    question: Court
    reponse_expert: Texte
    recommandations: list[Court] = Field(max_length=16)
    prochaines_etapes: list[Court] = Field(max_length=16)
    sources: list[Id] = Field(min_length=1, max_length=30)


class Transcript(Strict):
    texte: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300000)]


class Textes(Strict):
    textes: list[Texte] = Field(min_length=1, max_length=64)


class Vecteurs(Strict):
    vecteurs: list[list[float]]


class Trace(Strict):
    appel_id: Id
    fournisseur: str
    modele: str
    prompt_version: str | None


class Orientation(Strict):
    dossier_id: Id
    demande_id: Id
    destination: Literal["matching", "administrateur"]
    motif: str
    seuil: float
    qualification: Qualification | None
    trace: Trace
    decision_humaine: Decision | None = None
    criteres_matching: Etiquettes | None = None
    date_decision: str | None = None
