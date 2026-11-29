import json
import sys
import tempfile
import unittest
from pathlib import Path

import httpx

from compte_rendu.clients import ClientAudio, ClientConnaissances, ClientDossier, ClientPasserelle, IncidentService
from compte_rendu.generation import generer
from compte_rendu.metier import exporter_dossier
from compte_rendu.schemas import Contexte, Transcript
from compte_rendu.tests.exemples import CID, PID, contexte_json, cr_fictif, reponse_ia, transcript_json

RACINE = Path(__file__).resolve().parents[3]


class ClientsTests(unittest.TestCase):
    def client(self, classe, handler):
        client = classe("test", "http://service.invalid", transport=httpx.MockTransport(handler))
        self.addCleanup(client.fermer)
        return client

    def test_route_audio_et_version(self):
        def handler(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.path, f"/api/consultations/{CID}/transcript/")
            self.assertEqual(request.url.params["version"], "1")
            return httpx.Response(200, json=transcript_json())
        document = self.client(ClientAudio, handler).transcript(CID, version=1)
        self.assertEqual(str(document.project_id), PID)

    def test_audio_autre_consultation_refuse(self):
        with self.assertRaises(IncidentService):
            self.client(ClientAudio, lambda r: httpx.Response(200, json=transcript_json())).transcript(PID)

    def test_contexte_prive_verifie_avant_ia(self):
        ctx = contexte_json()
        ctx["dossier"][0]["source"]["dossier_id"] = "AUTRE"
        client = self.client(ClientConnaissances, lambda r: httpx.Response(200, json=ctx))
        with self.assertRaises(IncidentService):
            client.contexte({"id": PID, "description": "Fictif"})

    def test_erreurs_externes_sans_fuite_de_corps(self):
        for status in (401, 403, 422, 429, 500, 503):
            with self.subTest(status=status):
                client = self.client(ClientAudio, lambda r: httpx.Response(status, text="contenu-confidentiel"))
                with self.assertRaises(IncidentService) as erreur:
                    client.transcript(CID)
                self.assertNotIn("confidentiel", str(erreur.exception))
                self.assertIn(erreur.exception.http, (502, 503))

    def test_delai_depasse(self):
        def handler(request):
            raise httpx.ReadTimeout("secret-technique", request=request)
        with self.assertRaises(IncidentService) as erreur:
            self.client(ClientAudio, handler).transcript(CID)
        self.assertNotIn("secret", str(erreur.exception))

    def test_json_invalide_et_redirection_refuses(self):
        for response in (httpx.Response(200, text="pas du JSON"), httpx.Response(200, json=[]),
                         httpx.Response(302, headers={"Location": "http://autre.invalid"})):
            with self.subTest(response=response), self.assertRaises(IncidentService):
                self.client(ClientAudio, lambda r: response).transcript(CID)

    def test_entete_identite_dossier_et_route_reelles(self):
        def handler(request):
            self.assertEqual(request.url.path, f"/dossiers/{PID}/reprise")
            self.assertEqual(request.headers["X-Humai-Id"], "humai-fictif")
            return httpx.Response(200, json={"dossier": {"id": PID}})
        self.client(ClientDossier, handler).reprise(PID, "humai-fictif")

    def test_put_cr_compatible_et_accuse_verifie(self):
        cr = exporter_dossier(cr_fictif())
        def handler(request):
            self.assertEqual((request.method, request.url.path), ("PUT", "/cr"))
            self.assertEqual(json.loads(request.content), cr)
            return httpx.Response(200, json={"cr_id": 101, "statut": "brouillon"})
        self.assertEqual(self.client(ClientDossier, handler).ranger(cr)["cr_id"], 101)
        for reponse in ({"cr_id": 102, "statut": "brouillon"}, {"cr_id": 101, "statut": "publie"}, {}):
            with self.subTest(reponse=reponse), self.assertRaises(IncidentService):
                self.client(ClientDossier, lambda r: httpx.Response(200, json=reponse)).ranger(cr)

    def test_generation_et_sources_de_bout_en_bout_simulees(self):
        def kb(request):
            self.assertEqual(request.url.path, "/contexte")
            self.assertEqual(json.loads(request.content)["id"], PID)
            return httpx.Response(200, json=contexte_json())
        def ia(request):
            self.assertEqual(request.url.path, "/v1/brouillons")
            demande = json.loads(request.content)
            self.assertIn("HumAI : Préparez", demande["transcript"])
            self.assertEqual(demande["corpus"][0]["source"]["item_id"], 3)
            return httpx.Response(200, json=reponse_ia())
        contenu, sources, trace = generer(transcript_json(), {"id": PID, "description": "Fictif"},
                                          "Comment prévoir la trésorerie ?",
                                          connaissances=self.client(ClientConnaissances, kb),
                                          passerelle=self.client(ClientPasserelle, ia))
        self.assertEqual(contenu["sources"], ["T1", "D1", "C1"])
        self.assertEqual(sources["C1"]["source"]["chunk_id"], 8)


class ContratsVoisinsTests(unittest.TestCase):
    """Exécute le vrai code P2 et les schémas P3b, sans serveur externe ni fournisseur payant."""
    @classmethod
    def setUpClass(cls):
        sys.path[:0] = [str(RACINE / "humaisen-ia"), str(RACINE / "humaisen-dossier")]

    def test_vraie_passerelle_demo_et_son_schema_entree(self):
        from fastapi.testclient import TestClient
        from passerelle.api import creer_app
        from passerelle.config import Config
        from passerelle.service import Passerelle

        with tempfile.TemporaryDirectory() as dossier:
            config = Config("demo", "regles-fr-v1", "relecture-wav-v1", "hachage-v1", 384, "",
                            "demo-service", "demo-admin", .75, Path(dossier) / "test.sqlite3", (None,) * 4)
            with TestClient(creer_app(Passerelle(config))) as app:
                def route(request):
                    retour = app.post(request.url.path, content=request.content,
                                      headers={"Authorization": "Bearer demo-service", "Content-Type": "application/json"})
                    return httpx.Response(retour.status_code, content=retour.content)
                client = ClientPasserelle("passerelle", "http://test.invalid", transport=httpx.MockTransport(route))
                self.addCleanup(client.fermer)
                resultat = client.brouillon(PID, "Comment prévoir la trésorerie ?",
                                           Transcript.model_validate(transcript_json()),
                                           Contexte.model_validate(contexte_json()))
                from compte_rendu.schemas import convertir_brouillon
                contenu, sources, trace = convertir_brouillon(resultat, Transcript.model_validate(transcript_json()),
                                                               Contexte.model_validate(contexte_json()), PID)
                self.assertIn("tableau hebdomadaire", contenu["reponse_expert"])
                self.assertEqual(trace["fournisseur"], "demo")
                self.assertEqual(set(sources), {"T1", "D1"})

    def test_vrai_schema_du_dossier_accepte_export(self):
        from dossier.api import CompteRenduIn
        cr = exporter_dossier(cr_fictif())
        valide = CompteRenduIn.model_validate(cr)
        self.assertEqual(valide.echange_id, 1)
        self.assertEqual(valide.contenu["sources"][0]["version"], 1)
