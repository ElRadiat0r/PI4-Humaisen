"""Clients des routes existantes. URLs et authentification fournies par le serveur."""
from urllib.parse import quote

import httpx

from .metier import ErreurMetier
from .schemas import Contexte, Transcript


class IncidentService(ErreurMetier):
    def __init__(self, service, code="service_indisponible", http=503):
        # Ne jamais exposer le corps distant (texte privé, chemin, jeton…).
        super().__init__(code, f"Le service {service} n'a pas fourni de réponse exploitable.", http)
        self.service = service


class ClientHTTP:
    def __init__(self, nom, url, *, headers=None, transport=None, timeout=10):
        self.nom = nom
        self.client = httpx.Client(base_url=url.rstrip("/") + "/", headers=headers,
                                   timeout=timeout, transport=transport, follow_redirects=False,
                                   trust_env=False)

    def fermer(self):
        self.client.close()

    def appeler(self, methode, chemin, **kwargs):
        try:
            r = self.client.request(methode, chemin, **kwargs)
            r.raise_for_status()
            valeur = r.json()
            if not isinstance(valeur, dict):
                raise ValueError("Objet JSON attendu")
            return valeur
        except httpx.HTTPStatusError as exc:
            permanent = 400 <= exc.response.status_code < 500 and exc.response.status_code not in (408, 429)
            raise IncidentService(self.nom, "service_refus" if permanent else "service_indisponible",
                                  502 if permanent else 503) from None
        except (httpx.RequestError, ValueError):
            raise IncidentService(self.nom) from None


class ClientAudio(ClientHTTP):
    def transcript(self, consultation_id, *, version=None):
        params = {} if version is None else {"version": version}
        resultat = self.appeler("GET", f"api/consultations/{quote(str(consultation_id), safe='')}/transcript/",
                               params=params)
        try:
            document = Transcript.model_validate(resultat)
            if str(document.consultation_id) != str(consultation_id):
                raise ValueError("Autre consultation")
            return document
        except ValueError:
            raise IncidentService(self.nom, "transcript_invalide", 502) from None


class ClientConnaissances(ClientHTTP):
    def contexte(self, dossier):
        resultat = self.appeler("POST", "contexte", json=dossier)
        try:
            return Contexte.model_validate(resultat).verifier_dossier(dossier["id"])
        except ValueError:
            raise IncidentService(self.nom, "contexte_invalide", 502) from None


class ClientPasserelle(ClientHTTP):
    def brouillon(self, dossier_id, question, transcript, contexte):
        return self.appeler("POST", "v1/brouillons", json={
            "dossier_id": dossier_id, "consultation_id": str(transcript.consultation_id),
            "question": question, "transcript": transcript.texte_attribue(),
            "dossier": [e.model_dump(exclude_none=True) for e in contexte.dossier],
            "corpus": [e.model_dump(exclude_none=True) for e in contexte.corpus],
        })


class ClientDossier(ClientHTTP):
    def reprise(self, dossier_id, humai_id):
        return self.appeler("GET", f"dossiers/{quote(dossier_id, safe='')}/reprise",
                            headers={"X-Humai-Id": humai_id})

    def lire_cr(self, dossier_id, cr_id, humai_id):
        return self.appeler("GET", f"dossiers/{quote(dossier_id, safe='')}/cr/{cr_id}",
                            headers={"X-Humai-Id": humai_id})

    def ranger(self, cr):
        resultat = self.appeler("PUT", "cr", json=cr)
        if (type(resultat.get("cr_id")) is not int or resultat["cr_id"] <= 0
                or resultat.get("statut") != cr["statut"]
                or (cr.get("id") is not None and resultat["cr_id"] != cr["id"])):
            raise IncidentService(self.nom, "accuse_dossier_invalide", 502)
        return resultat
