import importlib.util
import json
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from demonstration import BASE, SERVICE, configuration_demo
from passerelle.api import creer_app
from passerelle.config import Config, MODELES
from passerelle.demo import Demonstration, PAROLE_TEMOIN
from passerelle.fournisseurs import FournisseurHTTP
from passerelle.schemas import Demande
from passerelle.service import Passerelle


class ContratsHTTP(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = configuration_demo(tmp.name)
        self.demande = Demande(dossier_id="DOS", demande_id="Q1", description="Ma trésorerie est bloquée.")
        self.attendu = Demonstration().generer("qualification", "", "", self.demande.model_dump()).valeur

    def adaptateur(self, nom, repondre, prix=(2, 8, .6, .2)):
        llm, stt, embed, dim = MODELES[nom]
        cfg = replace(self.config, fournisseur=nom, llm=llm, stt=stt, embedding=embed, dimension=dim,
                      cle_api="cle-fictive", prix=prix)
        http = FournisseurHTTP(cfg, httpx.MockTransport(repondre))
        self.addCleanup(http.close)
        return Passerelle(cfg, http)

    def test_contrats_openai_et_mistral(self):
        audio = (BASE/"exemples/appel_fictif.wav").read_bytes()
        for nom, domaine in [("openai","api.openai.com"),("mistral","api.mistral.ai")]:
            with self.subTest(nom=nom):
                dim = MODELES[nom][3]
                def repondre(req):
                    self.assertEqual(req.url.host, domaine)
                    self.assertEqual(req.headers["Authorization"], "Bearer cle-fictive")
                    if req.url.path.endswith("/chat/completions"):
                        corps = json.loads(req.content)
                        self.assertIn("Schéma JSON", corps["messages"][0]["content"])
                        self.assertNotIn("dossier_id", json.loads(corps["messages"][1]["content"]))
                        self.assertEqual(corps["response_format"], {"type":"json_object"})
                        return httpx.Response(200,json={"choices":[{"message":{"content":self.attendu}}],
                                                       "usage":{"prompt_tokens":100,"completion_tokens":20}})
                    if req.url.path.endswith("/audio/transcriptions"):
                        self.assertIn("multipart/form-data",req.headers["Content-Type"])
                        self.assertIn(audio, req.content)
                        self.assertIn(MODELES[nom][1].encode(),req.content)
                        return httpx.Response(200,json={"text":PAROLE_TEMOIN})
                    self.assertEqual(req.url.path, "/v1/embeddings")
                    self.assertEqual(json.loads(req.content)["input"], ["alpha","beta"])
                    return httpx.Response(200,json={"data":[{"index":1,"embedding":[.2]*dim},
                                                            {"index":0,"embedding":[.1]*dim}],
                                                   "usage":{"prompt_tokens":16}})
                ia = self.adaptateur(nom, repondre)
                q = self.demande.model_copy(update={"demande_id":nom})
                r = ia.qualifier(q)
                self.assertEqual(r.destination, "matching")
                m = ia.stock.mesure(r.trace.appel_id)
                self.assertAlmostEqual(m["cout_estime_usd"],.00036)
                self.assertEqual((m["tokens_entree"],m["tokens_sortie"]), (100,20))
                a = ia.transcrire("DOS", "C1", True, audio, "en")
                m = ia.stock.mesure(a["trace"]["appel_id"])
                self.assertAlmostEqual(m["cout_estime_usd"], m["secondes_audio"]*.6/60)
                v = ia.encoder(["alpha","beta"])
                self.assertEqual([x[0] for x in v["vecteurs"]],[.1,.2])
                self.assertAlmostEqual(ia.stock.mesure(v["trace"]["appel_id"])["cout_estime_usd"],16*.2/1e6)

    def test_tarif_absent_et_sortie_invalide_facturable(self):
        def repondre(req):
            return httpx.Response(200,json={"choices":[{"message":{"content":"{}"}}],
                                           "usage":{"prompt_tokens":100,"completion_tokens":20}})
        ia = self.adaptateur("mistral", repondre)
        a = ia.qualifier(self.demande)
        m = ia.stock.mesure(a.trace.appel_id)
        self.assertEqual((a.destination, m["succes"]), ("administrateur", 0))
        self.assertAlmostEqual(m["cout_estime_usd"], .00036)
        ia = self.adaptateur("mistral", repondre, (None,)*4)
        b = ia.qualifier(self.demande.model_copy(update={"demande_id":"Q2"}))
        self.assertIsNone(ia.stock.mesure(b.trace.appel_id)["cout_estime_usd"])
        self.assertEqual(ia.stock.mesures()[0]["couts_inconnus"], 1)

    def test_delai_quota_et_usage_absent(self):
        def timeout(req):
            raise httpx.ReadTimeout("Fin du délai")
        for code, repondre in [
            ("delai_fournisseur",timeout),
            ("quota_fournisseur",lambda req:httpx.Response(429,json={})),
            ("reponse_invalide",lambda req:httpx.Response(200,text="illisible")),
            ("qualification_complete",lambda req:httpx.Response(200,json={"choices":[{"message":{"content":self.attendu}}]}))
        ]:
            with self.subTest(code=code):
                ia = self.adaptateur("openai",repondre)
                r = ia.qualifier(self.demande.model_copy(update={"demande_id":code}))
                self.assertEqual(r.motif, code)
                self.assertIsNone(ia.stock.mesure(r.trace.appel_id)["cout_estime_usd"])

    def test_client_personne_4_sur_routes_reelles(self):
        code = BASE.parent/"humaisen-kb/kb/gateway_embeddings.py"
        spec = importlib.util.spec_from_file_location("gateway_embeddings",code)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with TestClient(creer_app(Passerelle(self.config)), headers=SERVICE) as http:
            kb = module.GatewayEmbeddings(client=http)
            resultats = kb.embed(["petit corpus"]*65)
            self.assertEqual(kb.dim, 384)
            self.assertEqual(len(resultats), 65)
            self.assertEqual(len(resultats[0]),384)
            self.assertEqual(http.get("/v1/mesures",headers={"Authorization":"Bearer demo-admin"}).json()[0]["appels"],2)

    def test_configuration_distante(self):
        with patch.dict("os.environ", {"IA_FOURNISSEUR":"openai","OPENAI_API_KEY":"fictive"}, clear=True):
            with self.assertRaises(ValueError):
                Config.env()
        with patch.dict("os.environ", {"IA_SEUIL":"nan"}, clear=True):
            with self.assertRaises(ValueError):
                Config.env()


if __name__ == "__main__":
    unittest.main()
