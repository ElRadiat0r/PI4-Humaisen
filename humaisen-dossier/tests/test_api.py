"""Parcours HTTP minimal (sauté sans PostgreSQL de test)."""
import pytest
from fastapi.testclient import TestClient

from conftest import TEST_URL
from dossier import config, similarite


@pytest.fixture
def client(conn, encodeur, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", TEST_URL)
    monkeypatch.setattr(similarite, "get_encodeur", lambda nom=None: encodeur)
    monkeypatch.setattr("dossier.depot.get_encodeur", lambda nom=None: encodeur)
    from dossier.api import app
    with TestClient(app) as c:
        yield c


def test_parcours_http(client):
    assert client.post("/dossiers", json={"id": "D-API", "client_id": "c", "titre": "T", "description": "B",
                                          "referent": "h-ref", "consentement_reprise": True}).status_code == 201
    q = client.post("/dossiers/D-API/questions", json={"texte": "Découvert à la banque", "posee_par": "c",
                                                       "titre_branche": "Trésorerie"}).json()
    assert q["decision"]["mode"] == "nouvelle_branche"
    e = client.post("/dossiers/D-API/echanges", json={"humai_id": "h-ref", "debut": "2026-10-01T10:00:00+00:00",
                                                      "question_ids": [q["question_id"]]}).json()["echange_id"]
    cr = {"id": 900, "dossier_id": "D-API", "echange_id": e, "statut": "publie", "auteur_humai_id": "h-ref",
          "valide_par": "h-ref", "valide_le": "2026-10-02T10:00:00+00:00",
          "questions_traitees": [{"question_id": q["question_id"], "reponse": "complete"}],
          "contenu": {"reponse_expert": "Réponse publiée.", "recommandations": []}}
    assert client.put("/cr", json=cr).status_code == 200
    assert client.put("/cr", json=cr | {"id": 901, "valide_par": None}).status_code == 422

    assert client.get("/dossiers/D-API/reprise", headers={"X-Humai-Id": "h-autre"}).status_code == 403
    client.post("/dossiers/D-API/intervenants", json={"humai_id": "h-rep", "role": "reprise", "ajoute_par": "admin"})
    v = client.get("/dossiers/D-API/reprise", headers={"X-Humai-Id": "h-rep"}).json()
    assert [c["id"] for c in v["cr_publies"]] == [900]
    md = client.get("/dossiers/D-API/reprise?format=markdown", headers={"X-Humai-Id": "h-rep"}).text
    assert md.startswith("# Reprise du dossier D-API")
    assert client.get("/dossiers/D-API/cr/900", headers={"X-Humai-Id": "h-rep"}).status_code == 200
    assert client.get("/dossiers/D-API/schema", headers={"X-Humai-Id": "h-rep"}).text.startswith("flowchart")
