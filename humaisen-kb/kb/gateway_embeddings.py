"""Client de la passerelle IA (personne 2), compatible avec EmbeddingProvider."""
import os

import httpx


class GatewayEmbeddings:
    name = "passerelle"

    def __init__(self, *, client=None):
        self.client = client or httpx.Client(
            base_url=os.getenv("KB_PASSERELLE_URL", "http://127.0.0.1:8002"),
            headers={"Authorization": "Bearer " + os.getenv("IA_SERVICE_TOKEN", "demo-service")},
            timeout=100,
        )
        reponse = self.client.get("/v1/embeddings/info")
        reponse.raise_for_status()
        info = reponse.json()
        self.dim, self.modele, self.fournisseur = info["dimension"], info["modele"], info["fournisseur"]

    def embed(self, textes):
        vecteurs = []
        for debut in range(0, len(textes), 64):
            lot = textes[debut:debut+64]
            reponse = self.client.post("/v1/embeddings", json={"textes": lot})
            reponse.raise_for_status()
            contenu = reponse.json()
            trace = contenu["trace"]
            if (contenu["dimension"] != self.dim or len(contenu["vecteurs"]) != len(lot)
                    or (trace["modele"], trace["fournisseur"]) != (self.modele, self.fournisseur)):
                raise RuntimeError("La configuration des embeddings a changé pendant la session.")
            vecteurs.extend(contenu["vecteurs"])
        return vecteurs
