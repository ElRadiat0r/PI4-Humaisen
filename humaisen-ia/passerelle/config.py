import math
import os
from dataclasses import dataclass
from pathlib import Path


MODELES = {
    "demo": ("regles-fr-v1", "relecture-wav-v1", "hachage-v1", 384),
    "openai": ("gpt-4.1-mini", "whisper-1", "text-embedding-3-small", 1536),
    "mistral": ("mistral-small-latest", "voxtral-mini-latest", "mistral-embed", 1024),
}


@dataclass(frozen=True)
class Config:
    fournisseur: str
    llm: str
    stt: str
    embedding: str
    dimension: int
    cle_api: str
    service_token: str
    admin_token: str
    seuil: float
    db: Path
    prix: tuple[float | None, float | None, float | None, float | None]

    @classmethod
    def env(cls):
        nom = os.getenv("IA_FOURNISSEUR", "demo")
        if nom not in MODELES:
            raise ValueError("IA_FOURNISSEUR doit être demo, mistral ou openai.")
        llm, stt, embedding, dimension = MODELES[nom]
        demo = nom == "demo"
        service = os.getenv("IA_SERVICE_TOKEN", "demo-service" if demo else "")
        admin = os.getenv("IA_ADMIN_TOKEN", "demo-admin" if demo else "")
        cle = os.getenv(nom.upper() + "_API_KEY", "") if not demo else ""
        if not service or not admin or service == admin:
            raise ValueError("Configurer deux jetons internes distincts.")
        if not demo and (not cle or {service, admin} & {"demo-service", "demo-admin"}):
            raise ValueError("Configurer la clé fournisseur et des jetons internes propres à cet environnement.")
        seuil = float(os.getenv("IA_SEUIL", "0.75"))
        if not 0 <= seuil <= 1:
            raise ValueError("IA_SEUIL doit appartenir à [0, 1].")
        tarifs = []
        for cle_tarif in ("ENTREE_M", "SORTIE_M", "AUDIO_MIN", "EMBED_M"):
            valeur = os.getenv("IA_USD_" + cle_tarif)
            tarif = float(valeur) if valeur else None
            if tarif is not None and (tarif < 0 or not math.isfinite(tarif)):
                raise ValueError("Tarif USD invalide.")
            tarifs.append(tarif)
        if not demo:
            llm = os.getenv("IA_MODELE_LLM", llm)
            stt = os.getenv("IA_MODELE_STT", stt)
            embedding = os.getenv("IA_MODELE_EMBED", embedding)
            dimension = int(os.getenv("IA_DIMENSION", str(dimension)))
        if not 1 <= dimension <= 8192:
            raise ValueError("IA_DIMENSION invalide.")
        return cls(nom, llm, stt, embedding, dimension, cle, service, admin, seuil,
                   Path(os.getenv("IA_DB", "var/passerelle.sqlite3")), tuple(tarifs))
