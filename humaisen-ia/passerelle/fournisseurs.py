"""Transport des appels IA. Aucun état métier ne dépend d'un fournisseur."""
import json
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


@dataclass
class Reponse:
    valeur: Any
    entree: int | None = None
    sortie: int | None = None


class Incident(Exception):
    def __init__(self, code: str, http: int = 502):
        super().__init__(code)
        self.code, self.http = code, http


class Fournisseur(Protocol):
    def generer(self, tache: str, modele: str, systeme: str, donnees: dict) -> Reponse: ...
    def transcrire(self, modele: str, audio: bytes, langue: str) -> Reponse: ...
    def encoder(self, modele: str, textes: list[str]) -> Reponse: ...


class FournisseurHTTP:
    URLS = {"mistral": "https://api.mistral.ai/v1/", "openai": "https://api.openai.com/v1/"}

    def __init__(self, config, transport=None):
        self.nom = config.fournisseur
        self.client = httpx.Client(base_url=self.URLS[self.nom],
                                   headers={"Authorization": f"Bearer {config.cle_api}"},
                                   timeout=httpx.Timeout(90, connect=7), transport=transport)

    def close(self):
        self.client.close()

    def _post(self, route, **kwargs):
        try:
            response = self.client.post(route, **kwargs)
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise Incident("delai_fournisseur", 504) from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            raise Incident("quota_fournisseur" if code == 429 else "erreur_fournisseur",
                           503 if code == 429 or code >= 500 else 502) from exc
        except httpx.RequestError as exc:
            raise Incident("fournisseur_indisponible", 503) from exc
        try:
            objet = response.json()
            if not isinstance(objet, dict):
                raise ValueError("Objet attendu")
            return objet
        except (ValueError, UnicodeError) as exc:
            raise Incident("reponse_invalide") from exc

    @staticmethod
    def _usage(response, champ):
        usage = response.get("usage")
        valeur = usage.get(champ) if isinstance(usage, dict) else None
        return valeur if type(valeur) is int and valeur >= 0 else None

    def generer(self, tache, modele, systeme, donnees):
        response = self._post("chat/completions", json={
            "model": modele, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": systeme},
                         {"role": "user", "content": json.dumps(donnees, ensure_ascii=False)}],
        })
        choices = response.get("choices")
        message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
        contenu = message.get("content") if isinstance(message, dict) else None
        return Reponse(contenu, self._usage(response, "prompt_tokens"), self._usage(response, "completion_tokens"))

    def transcrire(self, modele, audio, langue):
        champs = {"model": modele, "language": langue}
        if self.nom == "mistral":
            champs["stream"] = "false"
        else:
            champs["response_format"] = "json"
        response = self._post("audio/transcriptions", data=champs,
                              files={"file": ("consultation.wav", audio, "audio/wav")})
        return Reponse({"texte": response.get("text")})

    def encoder(self, modele, textes):
        response = self._post("embeddings", json={"model": modele, "input": textes})
        data = response.get("data")
        valeurs = None
        if isinstance(data, list) and all(isinstance(x, dict) and type(x.get("index")) is int for x in data):
            ordre = sorted(data, key=lambda x: x["index"])
            if [x["index"] for x in ordre] == list(range(len(textes))):
                valeurs = [x.get("embedding") for x in ordre]
        return Reponse({"vecteurs": valeurs}, self._usage(response, "prompt_tokens"), 0)
