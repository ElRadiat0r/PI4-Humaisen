import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient

from demonstration import ADMIN, BASE, SERVICE, configuration_demo
from passerelle.api import creer_app
from passerelle.demo import Demonstration, PAROLE_TEMOIN
from passerelle.fournisseurs import Incident, Reponse
from passerelle.schemas import Demande
from passerelle.service import Passerelle

Q = {"dossier_id": "D-001", "demande_id": "Q-001", "description": "Ma trésorerie est bloquée demain."}
INDECIS = dict(Q, description="Je cherche un avis.")
DECISION = dict(agent_id="A-TEST", motif="La demande concerne une embauche.", domaine="rh_management",
                urgence="normale", niveau_expert="confirme")
CR = dict(dossier_id="D-001", consultation_id="C-01", question="Que faut-il examiner ?",
          transcript="Client : Que vérifier ?\nHumAI : Comparez les encaissements et les décaissements.",
          dossier=[{"origine": "dossier", "extrait": "Suivi mensuel.", "source": {"dossier_id": "D-001", "element": "description"}}],
          corpus=[{"origine": "corpus", "extrait": "Guide de trésorerie.", "type": "ressource", "score": .032,
                   "similarite": .71, "source": {"item_id": 2, "chunk_id": 3, "titre": "Guide"}}])


class TestsPasserelle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = configuration_demo(tmp.name)
        self.ia = Passerelle(self.config)
        self.client = TestClient(creer_app(self.ia))
        self.addCleanup(self.client.close)

    def qualifier(self, objet=Q):
        return self.client.post("/v1/qualifications", headers=SERVICE, json=objet)

    def audio(self, contenu, consentement="true"):
        return self.client.post("/v1/transcriptions", headers=SERVICE,
                                data={"dossier_id": "D-001", "consultation_id": "C-01",
                                      "consentement": consentement, "langue": "en"},
                                files={"audio": ("appel.wav", contenu, "audio/wav")})

    def test_qualification_automatique(self):
        r = self.qualifier().json()
        self.assertEqual((r["destination"], r["qualification"]["confiance"]), ("matching", .90))
        self.assertEqual(r["criteres_matching"], {"domaine":"finance_pme","urgence":"immediate","niveau_expert":"confirme"})
        self.assertEqual(r["trace"]["prompt_version"], "qualification.v1")

    def test_cas_fictifs_et_echeances(self):
        cas = json.loads((BASE/"exemples/cas_qualification.json").read_text(encoding="utf-8"))
        for item in cas:
            with self.subTest(id=item["id"]):
                r = self.qualifier(dict(Q, demande_id=item["id"], description=item["description"])).json()
                q = r["qualification"]
                self.assertEqual([q[k] for k in ("domaine","urgence","niveau_expert")]+[r["destination"]], item["attendu"])
        for n, (delai, attendu) in enumerate([("sous 48 h","immediate"),("sous 49 heures","prioritaire"),
                                               ("dans 7 jours","prioritaire"),("dans 8 jours","normale")]):
            r = self.qualifier(dict(Q, demande_id=f"T{n}",description="Revoir mon bilan "+delai)).json()
            self.assertEqual(r["qualification"]["urgence"], attendu)

    def test_file_persistante_et_decision(self):
        r = self.qualifier(INDECIS).json()
        self.assertEqual(r["destination"], "administrateur")
        self.assertIsNone(r["criteres_matching"])
        self.assertEqual(Passerelle(self.config).stock.revues(50, 0)[0].demande_id, "Q-001")
        rep = self.client.post("/v1/revues/D-001/Q-001", headers=ADMIN, json=DECISION).json()
        self.assertEqual(rep["qualification"], r["qualification"])
        self.assertEqual(rep["criteres_matching"]["domaine"], "rh_management")
        self.assertEqual(rep["decision_humaine"]["agent_id"], "A-TEST")
        self.assertIsNotNone(rep["date_decision"])
        self.assertEqual(self.client.get("/v1/revues", headers=ADMIN).json(), [])
        self.assertEqual(self.client.get("/v1/qualifications/D-001/Q-001", headers=SERVICE).json(), rep)
        self.assertEqual(self.client.post("/v1/revues/D-001/Q-001", headers=ADMIN, json=DECISION).json(), rep)
        self.assertEqual(self.client.post("/v1/revues/D-001/Q-001", headers=ADMIN,
                                         json=dict(DECISION, motif="Autre décision")).status_code, 409)

    def test_seuil_et_inconnu(self):
        original = json.loads(Demonstration().generer("qualification", "", "", dict(Q, contexte="")).valeur)
        for i, (score, domaine, attendu) in enumerate([
            (.749, "finance_pme", "administrateur"), (.750, "finance_pme", "matching"),
            (.92, "indetermine", "administrateur")]):
            with self.subTest(score=score), patch.object(self.ia.fournisseur, "generer",
                     return_value=Reponse(json.dumps(dict(original, confiance=score, domaine=domaine)))):
                self.assertEqual(self.qualifier(dict(Q, demande_id=f"Q{i}")).json()["destination"], attendu)

    def test_reponses_invalides_rejetees(self):
        base = json.loads(Demonstration().generer("qualification", "", "", dict(Q, contexte="")).valeur)
        for i, brut in enumerate(["pas du JSON", json.dumps(dict(base, confiance=1.2)), json.dumps(dict(base, urgence="haute")),
                                  json.dumps(dict(base, confiance="0.9")), json.dumps(dict(base, destination="matching")),
                                  json.dumps({"domaine": "finance_pme"})]):
            with self.subTest(i=i), patch.object(self.ia.fournisseur, "generer", return_value=Reponse(brut)):
                r = self.qualifier(dict(Q, demande_id=f"Q{i}")).json()
                self.assertEqual((r["motif"],r["destination"],r["qualification"]), ("reponse_invalide","administrateur",None))
        ligne = self.ia.stock.mesures()[0]
        self.assertEqual((ligne["appels"], ligne["echecs"], ligne["taux_echec"]), (6, 6, 1.0))

    def test_indisponibilite(self):
        with patch.object(self.ia.fournisseur, "generer", side_effect=Incident("delai_fournisseur", 504)):
            r = self.qualifier().json()
        self.assertEqual((r["destination"],r["motif"]), ("administrateur","delai_fournisseur"))
        self.assertEqual(self.ia.stock.mesure(r["trace"]["appel_id"])["succes"], 0)

    def test_rejeu_et_conflit(self):
        premier = self.qualifier().json()
        self.assertEqual(self.qualifier().json(), premier)
        self.assertEqual(self.qualifier(INDECIS).status_code, 409)
        self.assertEqual(self.ia.stock.mesures()[0]["appels"], 1)

    def test_demandes_simultanees(self):
        entre, libere = Event(), Event()
        origine = self.ia.fournisseur.generer
        def attendre(*args):
            entre.set()
            if not libere.wait(3):
                raise RuntimeError("Délai du test dépassé")
            return origine(*args)
        with patch.object(self.ia.fournisseur, "generer", side_effect=attendre), ThreadPoolExecutor(2) as pool:
            premier = pool.submit(self.ia.qualifier, Demande(**Q))
            try:
                self.assertTrue(entre.wait(2))
                with self.assertRaisesRegex(Incident,"qualification_en_cours"):
                    self.ia.qualifier(Demande(**Q))
            finally:
                libere.set()
            self.assertEqual(premier.result().destination, "matching")
        self.assertEqual(self.ia.stock.mesures()[0]["appels"], 1)

    def test_acces_et_entrees(self):
        self.assertEqual(self.client.post("/v1/qualifications", json=Q).status_code, 401)
        self.assertEqual(self.client.get("/v1/revues", headers=SERVICE).status_code, 403)
        self.assertEqual(self.client.get("/v1/mesures", headers=SERVICE).status_code, 403)
        self.assertEqual(self.qualifier(dict(Q, description="  ")).status_code, 422)
        self.assertEqual(self.qualifier(dict(Q, dossier_id="id invalide")).status_code, 422)
        self.assertEqual(self.ia.stock.mesures(), [])

    def test_audio_consentement_et_wav(self):
        audio = (BASE/"exemples/appel_fictif.wav").read_bytes()
        self.assertEqual(self.audio(audio, "false").status_code, 403)
        self.assertEqual(self.audio(b"pas un wav").status_code, 422)
        self.assertEqual(self.audio(audio[:-800]).status_code, 422)
        self.assertEqual(self.ia.stock.mesures(), [])
        r = self.audio(audio).json()
        self.assertEqual((r["dossier_id"], r["consultation_id"], r["texte"]), ("D-001", "C-01", PAROLE_TEMOIN))
        self.assertGreater(r["secondes_audio"], 1)
        self.assertEqual(self.ia.stock.mesure(r["trace"]["appel_id"])["cout_estime_usd"], 0)

    def test_autre_wav_non_simule(self):
        audio = bytearray((BASE/"exemples/appel_fictif.wav").read_bytes())
        audio[-2] ^= 1
        r = self.audio(bytes(audio))
        self.assertEqual((r.status_code, r.json()["detail"]), (422, "demo_audio_temoin_uniquement"))

    def test_brouillon_et_provenance(self):
        r = self.client.post("/v1/brouillons", headers=SERVICE, json=CR).json()
        self.assertEqual((r["statut"], r["brouillon"]["sources"]), ("brouillon_ia", ["T1", "D1"]))
        self.assertEqual(r["references"]["D1"]["origine"], "dossier")
        self.assertEqual(r["trace"]["prompt_version"], "brouillon_cr.v1")
        obj = dict(r["brouillon"], sources=["T1","C1"])
        with patch.object(self.ia.fournisseur, "generer", return_value=Reponse(json.dumps(obj))):
            rep = self.client.post("/v1/brouillons", headers=SERVICE, json=CR).json()
            self.assertEqual(rep["references"]["C1"]["source"], CR["corpus"][0]["source"])
        for sources in (["T1", "C99"], ["C1"], ["T1","T1"]):
            with patch.object(self.ia.fournisseur, "generer", return_value=Reponse(json.dumps(dict(obj, sources=sources)))):
                ret = self.client.post("/v1/brouillons", headers=SERVICE, json=CR)
                self.assertEqual((ret.status_code,ret.json()["detail"]), (502, "source_invalide"))
        autre = [dict(CR["dossier"][0], source={"dossier_id":"AUTRE","element":"description"})]
        self.assertEqual(self.client.post("/v1/brouillons", headers=SERVICE, json=dict(CR, dossier=autre)).status_code, 422)

    def test_embeddings_et_metriques(self):
        r = self.client.post("/v1/embeddings", headers=SERVICE, json={"textes":["titre","autre"]}).json()
        self.assertEqual([len(x) for x in r["vecteurs"]], [384,384])
        with patch.object(self.ia.fournisseur,"encoder",return_value=Reponse({"vecteurs":[[0.2]]})):
            self.assertEqual(self.client.post("/v1/embeddings", headers=SERVICE, json={"textes":["titre"]}).status_code, 502)
        m = self.client.get("/v1/mesures", headers=ADMIN).json()[0]
        self.assertEqual((m["appels"], m["echecs"], m["taux_echec"]), (2,1,0.5))
        trace = self.client.get("/v1/mesures/"+r["trace"]["appel_id"], headers=ADMIN).json()
        self.assertGreaterEqual(trace["latence_ms"], 0)
        self.assertNotIn("titre", json.dumps(trace))


if __name__ == "__main__":
    unittest.main()
