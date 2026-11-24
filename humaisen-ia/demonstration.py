"""Parcours de recette sans réseau ni compte fournisseur. Lancer depuis humaisen-ia."""
import json
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from passerelle.api import creer_app
from passerelle.config import Config, MODELES
from passerelle.service import Passerelle

BASE = Path(__file__).resolve().parent
SERVICE = {"Authorization": "Bearer demo-service"}
ADMIN = {"Authorization": "Bearer demo-admin"}


def configuration_demo(repertoire):
    llm, stt, emb, dim = MODELES["demo"]
    return Config("demo", llm, stt, emb, dim, "", "demo-service", "demo-admin", 0.75,
                  Path(repertoire) / "demo.sqlite3", (None, None, None, None))


def demander(client, route, **options):
    rep = client.post(route, **options)
    rep.raise_for_status()
    return rep.json()


def main():
    cas = json.loads((BASE / "exemples/cas_qualification.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        with TestClient(creer_app(Passerelle(configuration_demo(tmp)))) as client:
            corrects, automatiques, a_revoir = 0, 0, 0
            for item in cas:
                obj = {"dossier_id": "DOS-DEMO", "demande_id": item["id"], "description": item["description"]}
                res = demander(client, "/v1/qualifications", headers=SERVICE, json=obj)
                q = res["qualification"]
                obtenu = [q[k] for k in ("domaine", "urgence", "niveau_expert")] + [res["destination"]]
                corrects += int(obtenu == item["attendu"])
                automatiques += int(res["destination"] == "matching")
                a_revoir += int(res["destination"] == "administrateur")
                print(f"{item['id']} | {', '.join(obtenu)} | {q['confiance']:.2f} | "
                      f"{'conforme' if obtenu == item['attendu'] else 'écart : ' + ', '.join(item['attendu'])}")
            print(f"\n{corrects}/{len(cas)} cas entièrement conformes ; {automatiques} vers le matching, {a_revoir} vers l'administrateur.")
            file = client.get("/v1/revues", headers=ADMIN)
            file.raise_for_status()
            print("File avant revue :", ", ".join(r["demande_id"] for r in file.json()))
            decision = {"agent_id": "ADMIN-DEMO", "motif": "Le client précise que sa question concerne des impayés.",
                        "domaine": "finance_pme", "urgence": "normale", "niveau_expert": "confirme"}
            traite = demander(client, "/v1/revues/DOS-DEMO/Q10", headers=ADMIN, json=decision)
            print("Q10 après précision :", traite["destination"], traite["criteres_matching"])
            with (BASE / "exemples/appel_fictif.wav").open("rb") as f:
                trans = demander(client, "/v1/transcriptions", headers=SERVICE,
                                 data={"dossier_id": "DOS-DEMO", "consultation_id": "C-01",
                                       "consentement": "true", "langue": "en"},
                                 files={"audio": ("appel.wav", f, "audio/wav")})
            print("Audio témoin, texte de référence restitué :", trans["texte"])
            cr = demander(client, "/v1/brouillons", headers=SERVICE,
                          json={"dossier_id": "DOS-DEMO", "consultation_id": "C-01",
                                "question": "Quelle échéance le client mentionne-t-il ?", "transcript": trans["texte"]})
            print("Brouillon réservé au HumAI :", cr["statut"], "| sources :", cr["brouillon"]["sources"])
            enc = demander(client, "/v1/embeddings", headers=SERVICE, json={"textes": ["trésorerie"]})
            print("Vecteur de démonstration :", len(enc["vecteurs"][0]), "dimensions")
            met = client.get("/v1/mesures", headers=ADMIN)
            met.raise_for_status()
            for ligne in met.json():
                print(f"{ligne['operation']}: {ligne['appels']} appel(s), {ligne['echecs']} échec(s), "
                      f"latence moyenne {ligne['latence_moyenne_ms']} ms, "
                      f"coûts connus {ligne['somme_couts_connus_usd']} USD")


if __name__ == "__main__":
    main()
