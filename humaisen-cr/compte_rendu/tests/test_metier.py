import json
import unittest
from copy import deepcopy
from pathlib import Path

from pydantic import ValidationError

from compte_rendu import cycle
from compte_rendu.metier import ErreurMetier, contenu_dossier
from compte_rendu.schemas import Contexte, Transcript, convertir_brouillon
from compte_rendu.tests.exemples import PID, contexte_json, cr_fictif, reponse_ia, transcript_json


class CycleTests(unittest.TestCase):
    def setUp(self):
        self.cr = cr_fictif()
        self.humai = "humai-fictif"

    def valide(self):
        return cycle.valider(self.cr, self.humai, 1, confirme=True)

    def publie(self):
        return cycle.publier(self.valide(), self.humai, 2)

    def test_publication_exige_validation(self):
        with self.assertRaises(ErreurMetier):
            cycle.publier(self.cr, self.humai, 1)

    def test_cycle_complet_conserve_les_entrees(self):
        original = deepcopy(self.cr)
        correction = cycle.corriger(self.cr, self.humai, 1, self.cr["contenu"])
        valide = cycle.valider(correction, self.humai, 2, confirme=True)
        publie = cycle.publier(valide, self.humai, 3)
        self.assertEqual([self.cr["statut"], correction["statut"], valide["statut"], publie["statut"]],
                         ["brouillon", "en_correction", "valide", "publie"])
        self.assertEqual(self.cr, original)
        self.assertEqual(publie["valide_par"], self.humai)
        self.assertTrue(publie["valide_le"] and publie["publie_le"])

    def test_validation_exige_confirmation_explicite(self):
        for valeur in (False, None, "true", 1):
            with self.subTest(valeur=valeur), self.assertRaises(ErreurMetier):
                cycle.valider(self.cr, self.humai, 1, confirme=valeur)

    def test_seul_expert_responsable_peut_agir(self):
        for acteur in ("client-fictif", "autre-humai", "admin", None):
            with self.subTest(acteur=acteur), self.assertRaises(ErreurMetier):
                cycle.valider(self.cr, acteur, 1, confirme=True)

    def test_correction_annule_validation(self):
        cr = cycle.corriger(self.valide(), self.humai, 2, self.cr["contenu"])
        self.assertEqual(cr["statut"], "en_correction")
        self.assertIsNone(cr["valide_par"])
        self.assertIsNone(cr["valide_le"])
        with self.assertRaises(ErreurMetier):
            cycle.publier(cr, self.humai, 3)

    def test_publication_ne_peut_pas_etre_modifiee(self):
        with self.assertRaises(ErreurMetier):
            cycle.corriger(self.publie(), self.humai, 3, self.cr["contenu"])

    def test_nouvelle_version_garde_sources_et_lien(self):
        ancienne = self.publie()
        nouvelle = cycle.nouvelle_version(ancienne, self.humai, 3, 102)
        self.assertEqual((nouvelle["version"], nouvelle["remplace_cr_id"], nouvelle["statut"]),
                         (2, 101, "brouillon"))
        self.assertEqual(nouvelle["sources"], ancienne["sources"])
        self.assertIsNone(nouvelle["valide_le"])
        nouvelle["contenu"]["recommandations"].append("Correction fictive")
        self.assertNotEqual(nouvelle["contenu"], ancienne["contenu"])
        self.assertEqual(ancienne["statut"], "publie")

    def test_pas_de_version_d_un_brouillon(self):
        with self.assertRaises(ErreurMetier):
            cycle.nouvelle_version(self.cr, self.humai, 1, 102)

    def test_conflit_de_revision(self):
        for revision in (0, 2, True, "1"):
            with self.subTest(revision=revision), self.assertRaises(ErreurMetier):
                cycle.corriger(self.cr, self.humai, revision, self.cr["contenu"])

    def test_questions_non_changeables_mais_reponse_corrigeable(self):
        qs = [{"question_id": 1, "reponse": "complete"}]
        cr = cycle.corriger(self.cr, self.humai, 1, self.cr["contenu"], qs)
        self.assertEqual(cr["questions_traitees"], qs)
        with self.assertRaises(ErreurMetier):
            cycle.corriger(self.cr, self.humai, 1, self.cr["contenu"], [{"question_id": 2}])

    def test_client_ne_voit_ni_brouillon_ni_valide_ni_historique(self):
        for cr in (self.cr, self.valide()):
            with self.subTest(statut=cr["statut"]), self.assertRaises(ErreurMetier):
                cycle.lire(cr, "client-fictif", client_id="client-fictif")
        with self.assertRaises(ErreurMetier):
            cycle.lire(self.publie(), "client-fictif", client_id="client-fictif", historique=True)

    def test_client_lit_publication_sans_extraits_prives(self):
        cr = cycle.lire(self.publie(), "client-fictif", client_id="client-fictif")
        self.assertEqual(cr["statut"], "publie")
        self.assertNotIn("trace", cr)
        self.assertTrue(all("extrait" not in s and "segments" not in s for s in cr["sources"]))
        self.assertEqual(cr["sources"][2]["titre"], "Fiche fictive de trésorerie")

    def test_autre_client_ne_voit_pas_publication(self):
        with self.assertRaises(ErreurMetier):
            cycle.lire(self.publie(), "autre-client", client_id="client-fictif")

    def test_source_inventee_refusee(self):
        self.cr["contenu"]["sources"].append("C99")
        with self.assertRaises(ErreurMetier):
            cycle.valider(self.cr, self.humai, 1, confirme=True)

    def test_source_transcript_obligatoire(self):
        self.cr["contenu"]["sources"].remove("T1")
        with self.assertRaises(ValidationError):
            cycle.valider(self.cr, self.humai, 1, confirme=True)

    def test_champ_obligatoire_vide_refuse(self):
        self.cr["contenu"]["reponse_expert"] = "  "
        with self.assertRaises(ValidationError):
            cycle.valider(self.cr, self.humai, 1, confirme=True)

    def test_export_dossier_developpe_sources(self):
        contenu = contenu_dossier(self.cr["contenu"], self.cr["sources"])
        self.assertEqual(contenu["sources"][0]["version"], 1)
        self.assertEqual(contenu["sources"][0]["segments"][1]["recording_part"], 2)
        self.assertEqual(contenu["prochaines_etapes"][0]["qui"], None)


class ContratTests(unittest.TestCase):
    def convertir(self, reponse=None, contexte=None):
        return convertir_brouillon(reponse or reponse_ia(), Transcript.model_validate(transcript_json()),
                                  Contexte.model_validate(contexte or contexte_json()), PID)

    def test_exemples_reels_de_p1_acceptes(self):
        racine = Path(__file__).resolve().parents[3]
        fichiers = list((racine / "pipeline-audio/samples/transcripts").glob("*.json"))
        self.assertEqual(len(fichiers), 3)
        for fichier in fichiers:
            with self.subTest(fichier=fichier.name):
                Transcript.model_validate(json.loads(fichier.read_text(encoding="utf-8")))

    def test_champs_ajoutes_au_transcript_acceptes(self):
        document = transcript_json()
        document["champ_futur"] = True
        document["segments"][0]["champ_futur"] = True
        Transcript.model_validate(document)

    def test_transcript_incoherent_refuse(self):
        variantes = []
        for champ, valeur in (("schema_version", 2), ("full_text", "Texte différent"),
                               ("duration_s", 1), ("created_at", "2026-11-20T10:00:00"), ("segments", [])):
            doc = transcript_json()
            doc[champ] = valeur
            variantes.append(doc)
        doc = transcript_json()
        doc["segments"][1]["id"] = 0
        variantes.append(doc)
        for doc in variantes:
            with self.subTest(document=doc), self.assertRaises(ValidationError):
                Transcript.model_validate(doc)

    def test_locuteurs_conserves(self):
        texte = Transcript.model_validate(transcript_json()).texte_attribue()
        self.assertIn("Client : Comment prévoir", texte)
        self.assertIn("HumAI : Préparez", texte)

    def test_etapes_converties_sans_inventer_responsable_ni_echeance(self):
        contenu, sources, trace = self.convertir()
        self.assertEqual(contenu["points_en_suspens"], [])
        self.assertIsNone(contenu["prochaines_etapes"][0]["qui"])
        self.assertIsNone(contenu["prochaines_etapes"][0]["echeance"])
        self.assertEqual(len(sources["T1"]["empreinte"]), 64)
        self.assertEqual(trace["fournisseur"], "mock")

    def test_reponse_autre_consultation_refusee(self):
        reponse = reponse_ia()
        reponse["consultation_id"] = "autre-consultation"
        with self.assertRaises(ValueError):
            self.convertir(reponse)

    def test_reference_falsifiee_refusee(self):
        reponse = reponse_ia()
        reponse["references"]["C1"]["source"]["titre"] = "Autre titre"
        with self.assertRaises(ValueError):
            self.convertir(reponse)

    def test_contexte_autre_dossier_refuse(self):
        contexte = contexte_json()
        contexte["dossier"][0]["source"]["dossier_id"] = "AUTRE"
        with self.assertRaises(ValueError):
            self.convertir(contexte=contexte)

    def test_references_manquantes_ou_repetitions_refusees(self):
        reponse = reponse_ia()
        del reponse["references"]["D1"]
        with self.assertRaises(ValueError):
            self.convertir(reponse)
        reponse = reponse_ia()
        reponse["brouillon"]["sources"].append("T1")
        with self.assertRaises(ValueError):
            self.convertir(reponse)
