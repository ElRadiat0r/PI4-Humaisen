import hashlib
import json
import tempfile
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.test import override_settings, Client
from django.db import connection, close_old_connections
from django.utils import timezone
from rest_framework.test import APITransactionTestCase

from consultations.commun import Appointment, Artifact, Project
from consultations.models import Consultation
from compte_rendu import services
from compte_rendu.clients import IncidentService
from compte_rendu.metier import ErreurMetier, exporter_dossier
from compte_rendu.models import CompteRendu, Evenement, LiaisonDossier
from compte_rendu.tests.exemples import AID, CID, PID, transcript_json


@override_settings(DEBUG=True, CR_SERVICES_MODE="demo", LIVEKIT_URL="", LIVEKIT_API_URL="",
                   LIVEKIT_API_KEY="", LIVEKIT_API_SECRET="", LIVEKIT_RECORDINGS_DIR="")
class ModuleTests(APITransactionTestCase):
    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.reglages = override_settings(MEDIA_ROOT=self.media.name)
        self.reglages.enable()
        self.addCleanup(self.reglages.disable)
        User = get_user_model()
        self.humai = User.objects.create_user("humai-test")
        self.client_user = User.objects.create_user("client-test")
        self.autre = User.objects.create_user("autre-test")
        self.admin = User.objects.create_user("admin-test", is_staff=True)
        self.project = Project.objects.create(pk=PID, owner=self.client_user, recording_consent=True,
                                              problem_statement="Boutique fictive : prévoir la trésorerie.")
        self.appointment = Appointment.objects.create(pk=AID, project=self.project, expert=self.humai)
        self.consultation = Consultation.objects.create(pk=CID, appointment=self.appointment,
                                                        status="transcribed", recording_allowed=True, transcript_version=1)
        self.liaison = LiaisonDossier.objects.create(consultation=self.consultation, dossier_id=PID,
            client_dossier_id="client-fictif", humai_dossier_id="humai-fictif", expert=self.humai, echange_id=1,
            question="Comment prévoir ma trésorerie ?", questions_traitees=[{"question_id": 1, "reponse": "partielle"}],
            demonstration=True)
        contenu = json.dumps(transcript_json()).encode()
        self.artifact = Artifact(project=self.project, owner_type="consultation", owner_id=self.consultation.pk,
                                 type="transcript", version=1, checksum=hashlib.sha256(contenu).hexdigest())
        self.artifact.file.save("test.json", ContentFile(contenu))
        self.client.force_authenticate(self.humai)

    def creer(self):
        response = self.client.post("/api/comptes-rendus/", {"consultation_id": CID}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def action(self, cr, action, **kwargs):
        return self.client.post(f"/api/comptes-rendus/{cr['id']}/{action}/",
                                {"revision": cr["revision"], **kwargs}, format="json")

    def publier(self):
        cr = self.creer()
        response = self.action(cr, "valider", confirme=True)
        self.assertEqual(response.status_code, 200, response.data)
        response = self.action(response.data, "publier")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_cycle_persistant_et_notifications_ordonnees(self):
        cr = self.creer()
        contenu = deepcopy(cr["contenu"])
        contenu["points_en_suspens"] = ["Confirmer le délai fournisseur fictif."]
        correction = self.client.patch(f"/api/comptes-rendus/{cr['id']}/",
                                       {"revision": 1, "contenu": contenu}, format="json")
        self.assertEqual(correction.status_code, 200, correction.data)
        valide = self.action(correction.data, "valider", confirme=True)
        publie = self.action(valide.data, "publier")
        self.assertEqual(publie.status_code, 200, publie.data)
        courant = CompteRendu.objects.get(pk=cr["id"])
        self.assertEqual(courant.statut, "publie")
        self.assertEqual([e.document["statut"] for e in courant.evenements.all()],
                         ["brouillon", "en_correction", "valide", "publie"])
        self.assertTrue(all(e.envoi == "envoye" for e in courant.evenements.all()))
        self.assertEqual(courant.evenements.first().document["contenu"]["points_en_suspens"], [])

    def test_publication_directe_refusee(self):
        cr = self.creer()
        self.assertEqual(self.action(cr, "publier").status_code, 409)
        self.assertEqual(Evenement.objects.count(), 1)

    def test_confirmation_et_identite_ne_sont_pas_forgeables(self):
        cr = self.creer()
        for payload in ({"revision": 1, "confirme": False},
                        {"revision": 1, "confirme": True, "valide_par": "admin"}):
            response = self.client.post(f"/api/comptes-rendus/{cr['id']}/valider/", payload, format="json")
            self.assertEqual(response.status_code, 400)

    def test_client_ne_lit_ni_brouillon_ni_historique(self):
        cr = self.creer()
        self.client.force_authenticate(self.client_user)
        self.assertEqual(self.client.get(f"/api/comptes-rendus/{cr['id']}/").status_code, 404)
        self.assertEqual(self.client.get("/api/comptes-rendus/").data, [])
        self.assertEqual(self.client.get(f"/api/comptes-rendus/{cr['id']}/historique/").status_code, 404)

    def test_client_lit_publication_sans_brouillon_ni_extraits(self):
        cr = self.publier()
        self.client.force_authenticate(self.client_user)
        r = self.client.get(f"/api/comptes-rendus/{cr['id']}/")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("trace", r.data)
        self.assertNotIn("envois", r.data)
        self.assertTrue(all("extrait" not in s for s in r.data["sources"]))
        self.assertEqual(self.action(cr, "nouvelle-version").status_code, 403)

    def test_autre_utilisateur_et_admin_non_expert_refuses(self):
        cr = self.creer()
        for user in (self.autre, self.admin):
            self.client.force_authenticate(user)
            self.assertEqual(self.action(cr, "valider", confirme=True).status_code, 404)

    def test_authentification_obligatoire(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get("/api/comptes-rendus/").status_code, (401, 403))

    def test_connexion_session_et_protection_csrf_du_formulaire(self):
        self.humai.set_password("mot-de-passe-fictif")
        self.humai.save()
        navigateur = Client(enforce_csrf_checks=True)
        login = "/comptes-rendus/connexion/"
        navigateur.get(login)
        resultat = navigateur.post(login, {"username": self.humai.username, "password": "mot-de-passe-fictif",
                                           "csrfmiddlewaretoken": navigateur.cookies["csrftoken"].value})
        self.assertEqual(resultat.status_code, 302)
        self.assertEqual(navigateur.post("/comptes-rendus/", {"liaison": self.liaison.pk}).status_code, 403)
        resultat = navigateur.post("/comptes-rendus/", {"liaison": self.liaison.pk,
            "csrfmiddlewaretoken": navigateur.cookies["csrftoken"].value})
        self.assertEqual(resultat.status_code, 302)
        self.assertEqual(navigateur.get(resultat.url).status_code, 200)

    def test_lecture_dossier_distant_verifie_la_liaison_et_la_reponse(self):
        from compte_rendu import adaptateurs
        self.liaison.demonstration = False
        self.liaison.save()
        vue = {"dossier": {"id": PID, "client_id": "client-fictif", "description": "Besoin fictif"},
               "lecteur": {"humai_id": "humai-fictif"}, "echanges": [{"id": 1, "questions": [1]}]}
        @contextmanager
        def client(liaison):
            class Distant:
                def reprise(self, *args):
                    return vue
            yield Distant()
        with override_settings(CR_SERVICES_MODE="http"), patch("compte_rendu.adaptateurs.service_dossier", client):
            self.assertEqual(adaptateurs.contexte_dossier(self.liaison, self.project)["description"], "Besoin fictif")
            vue["dossier"]["client_id"] = "autre-client"
            with self.assertRaises(ErreurMetier):
                adaptateurs.contexte_dossier(self.liaison, self.project)
            vue["echanges"] = [1]
            with self.assertRaises(IncidentService):
                adaptateurs.contexte_dossier(self.liaison, self.project)

    def test_correction_apres_validation_annule_validation(self):
        cr = self.creer()
        valide = self.action(cr, "valider", confirme=True).data
        corrige = self.client.patch(f"/api/comptes-rendus/{cr['id']}/",
                                    {"revision": 2, "contenu": valide["contenu"]}, format="json")
        self.assertIsNone(corrige.data["valide_le"])
        self.assertEqual(self.action(corrige.data, "publier").status_code, 409)

    def test_requete_perimee_necrase_pas_correction(self):
        cr = self.creer()
        self.action(cr, "valider", confirme=True)
        r = self.client.patch(f"/api/comptes-rendus/{cr['id']}/", {"revision": 1, "contenu": cr["contenu"]}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(CompteRendu.objects.get().revision, 2)

    def test_version_publiee_figee_et_successeur_unique(self):
        cr = self.publier()
        self.assertEqual(self.client.patch(f"/api/comptes-rendus/{cr['id']}/",
                         {"revision": cr["revision"], "contenu": cr["contenu"]}, format="json").status_code, 409)
        suite = self.action(cr, "nouvelle-version")
        self.assertEqual(suite.status_code, 201, suite.data)
        self.assertEqual(suite.data["version"], 2)
        self.assertEqual(self.action(cr, "nouvelle-version").status_code, 409)
        self.assertEqual(CompteRendu.objects.get(pk=cr["id"]).document["statut"], "publie")
        self.client.force_authenticate(self.client_user)
        self.assertEqual(len(self.client.get("/api/comptes-rendus/").data), 1)

    def test_publication_et_historique_proteges_dans_orm(self):
        self.publier()
        cr = CompteRendu.objects.get()
        cr.document["contenu"]["question"] = "Modification interdite"
        with self.assertRaises(ValidationError):
            cr.save()
        evenement = Evenement.objects.first()
        evenement.document["statut"] = "publie"
        with self.assertRaises(ValidationError):
            evenement.save()

    def test_generation_rejouee_retrouve_le_meme_cr(self):
        cr = self.creer()
        with patch("compte_rendu.services.generer", side_effect=AssertionError("Pas de deuxième appel IA")):
            r = self.client.post("/api/comptes-rendus/", {"consultation_id": CID}, format="json")
        self.assertEqual((r.status_code, r.data["id"]), (200, cr["id"]))
        self.assertEqual(Evenement.objects.count(), 1)

    def test_generation_echouee_ne_cree_pas_cr(self):
        with patch("compte_rendu.services.generer", side_effect=IncidentService("passerelle")):
            r = self.client.post("/api/comptes-rendus/", {"consultation_id": CID}, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(CompteRendu.objects.count(), 0)
        self.assertEqual(Evenement.objects.count(), 0)

    def test_liaison_absente_exige_configuration(self):
        self.liaison.delete()
        r = self.client.post("/api/comptes-rendus/", {"consultation_id": CID}, format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "liaison_manquante"))

    def test_pas_de_consentement_pas_de_generation(self):
        Project.objects.filter(pk=PID).update(recording_consent=False)
        with patch("compte_rendu.services.generer") as ia:
            r = self.client.post("/api/comptes-rendus/", {"consultation_id": CID}, format="json")
        self.assertEqual(r.status_code, 403)
        ia.assert_not_called()

    def test_transcript_d_autre_projet_refuse(self):
        document = transcript_json()
        document["project_id"] = CID
        with patch("compte_rendu.services.audio.load_transcript", return_value=document):
            r = self.client.post("/api/comptes-rendus/", {"consultation_id": CID}, format="json")
        self.assertEqual(r.status_code, 502)

    def test_demo_refuse_dossier_non_fictif(self):
        self.liaison.demonstration = False
        self.liaison.save()
        r = self.client.post("/api/comptes-rendus/", {"consultation_id": CID}, format="json")
        self.assertEqual((r.status_code, r.data["code"]), (503, "demo_interdite"))

    def test_liaison_deja_utilisee_non_modifiable(self):
        self.creer()
        self.liaison.echange_id = 999
        with self.assertRaises(ValidationError):
            self.liaison.save()

    def test_page_expert_et_client_et_html_echappe(self):
        cr = self.publier()
        self.client.force_login(self.humai)
        r = self.client.get(f"/comptes-rendus/{cr['id']}/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Historique et transmission")
        self.client.force_login(self.client_user)
        r = self.client.get(f"/comptes-rendus/{cr['id']}/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "Historique et transmission")

    def test_formulaire_correction_et_validation(self):
        cr = self.creer()
        self.client.force_login(self.humai)
        url = f"/comptes-rendus/{cr['id']}/"
        self.assertEqual(self.client.get(url).status_code, 200)
        contenu = cr["contenu"]
        r = self.client.post(url, {"action": "correction", "revision": 1, "contexte": contenu["contexte"],
            "question": contenu["question"], "reponse_expert": "<script>alert('fictif')</script>",
            "recommandations": "Première recommandation\nSeconde recommandation", "points_en_suspens": "Délai ?",
            "sources": contenu["sources"], "question_1": "partielle", "etapes-TOTAL_FORMS": "1",
            "etapes-INITIAL_FORMS": "0", "etapes-0-action": "Préparer le tableau", "etapes-0-qui": "client"})
        self.assertEqual(r.status_code, 302)
        etat = CompteRendu.objects.get().document
        self.assertEqual(len(etat["contenu"]["recommandations"]), 2)
        r = self.client.post(url, {"action": "validation", "revision": 2, "confirme": "on"})
        self.assertEqual(r.status_code, 302)
        self.client.post(url, {"action": "publication", "revision": 3})
        self.assertContains(self.client.get(url), "&lt;script&gt;")

    def test_publication_reste_sauvee_si_envoi_echoue(self):
        cr = self.creer()
        cr = self.action(cr, "valider", confirme=True).data
        @contextmanager
        def panne(liaison):
            class Client:
                def ranger(self, cr):
                    raise IncidentService("dossier")
            yield Client()
        with patch("compte_rendu.adaptateurs.service_dossier", panne):
            r = self.action(cr, "publier")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(CompteRendu.objects.get().statut, "publie")
        self.assertEqual(Evenement.objects.last().envoi, "en_attente")
        services.synchroniser(self.liaison.pk)
        self.assertEqual(Evenement.objects.last().envoi, "envoye")

    def test_creation_ambigue_ne_se_rejoue_pas(self):
        cr, _ = services.creer(CID, self.humai)
        @contextmanager
        def panne(liaison):
            class Client:
                def ranger(self, payload):
                    self_test.assertIsNone(payload["id"])
                    raise IncidentService("dossier")
            yield Client()
        self_test = self
        with patch("compte_rendu.adaptateurs.service_dossier", panne):
            services.synchroniser(self.liaison.pk)
        self.assertEqual(Evenement.objects.get().envoi, "a_reconcilier")
        services.synchroniser(self.liaison.pk)
        self.assertEqual(Evenement.objects.get().tentatives, 1)
        self.assertIsNone(CompteRendu.objects.get().dossier_cr_id)

    def test_reservation_durable_avant_envoi_et_pas_de_double_worker(self):
        services.creer(CID, self.humai)
        @contextmanager
        def client(liaison):
            class Client:
                def ranger(inner, payload):
                    self.assertEqual(Evenement.objects.get().envoi, "en_cours")
                    self.assertEqual(services.synchroniser(self.liaison.pk), 0)
                    return {"cr_id": 700, "statut": "brouillon"}
            yield Client()
        with patch("compte_rendu.adaptateurs.service_dossier", client):
            self.assertEqual(services.synchroniser(self.liaison.pk), 1)
        self.assertEqual(CompteRendu.objects.get().dossier_cr_id, 700)

    def test_reservation_abandonnee_exige_reconciliation(self):
        services.creer(CID, self.humai)
        e = Evenement.objects.get()
        e.envoi, e.commence_le = "en_cours", timezone.now() - timedelta(minutes=3)
        e.save()
        services.synchroniser(self.liaison.pk)
        self.assertEqual(Evenement.objects.get().envoi, "a_reconcilier")

    def test_erreur_de_validation_distante_peut_etre_reessayee(self):
        services.creer(CID, self.humai)
        @contextmanager
        def client(liaison):
            class Client:
                def ranger(self, payload):
                    raise IncidentService("dossier", "service_refus", 502)
            yield Client()
        with patch("compte_rendu.adaptateurs.service_dossier", client):
            services.synchroniser(self.liaison.pk)
        self.assertEqual(Evenement.objects.get().envoi, "en_attente")
        self.assertEqual(services.synchroniser(self.liaison.pk), 1)

    def test_reconciliation_verifie_le_document_distant(self):
        cr, _ = services.creer(CID, self.humai)
        e = Evenement.objects.get()
        e.envoi = "a_reconcilier"
        e.save()
        distant = exporter_dossier(cr.document)
        distant.update(id=700, questions={"1": "partielle"})
        @contextmanager
        def client(liaison):
            class Client:
                def lire_cr(self, *args):
                    return distant
            yield Client()
        with patch("compte_rendu.adaptateurs.service_dossier", client):
            copie = distant["contenu"]["question"]
            distant["contenu"]["question"] = "Autre question"
            with self.assertRaises(ErreurMetier):
                services.reconcilier(e.pk, 700)
            distant["contenu"]["question"] = copie
            services.reconcilier(e.pk, 700)
        self.assertEqual(CompteRendu.objects.get().dossier_cr_id, 700)
        self.assertEqual(Evenement.objects.get().envoi, "envoye")

    def test_deux_validations_simultanees_une_seule_acceptee_postgres(self):
        if connection.vendor != "postgresql":
            self.skipTest("Verrous de lignes : PostgreSQL requis")
        cr, _ = services.creer(CID, self.humai)
        barriere = threading.Barrier(2)
        def valider():
            close_old_connections()
            try:
                user = get_user_model().objects.get(pk=self.humai.pk)
                barriere.wait(timeout=10)
                try:
                    services.agir(cr.pk, user, "validation", 1, confirme=True)
                    return "ok"
                except ErreurMetier as exc:
                    return exc.code
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            resultats = list(pool.map(lambda _: valider(), range(2)))
        self.assertCountEqual(resultats, ["ok", "revision_obsolete"])
        self.assertEqual(Evenement.objects.count(), 2)

    def test_dossier_reel_postgres_recoit_versions_et_statuts(self):
        if connection.vendor != "postgresql":
            self.skipTest("Projection P3b réelle : PostgreSQL requis")
        import httpx
        import psycopg
        from psycopg import sql
        from psycopg.rows import dict_row
        from fastapi.testclient import TestClient
        from compte_rendu.clients import ClientDossier
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "humaisen-dossier"))
        from dossier import api as dossier_api, db as dossier_db, depot

        cfg = connection.settings_dict
        schema = "cr_test_" + uuid4().hex
        params = dict(dbname=cfg["NAME"], user=cfg["USER"], password=cfg["PASSWORD"],
                      host=cfg["HOST"], port=cfg["PORT"], row_factory=dict_row)
        with psycopg.connect(**params) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        def connexion():
            return psycopg.connect(**params, options=f"-csearch_path={schema}")
        try:
            with connexion() as conn:
                dossier_db.initialiser_schema(conn)
                depot.creer_dossier(conn, PID, "client-fictif", "Boutique fictive", "Trésorerie fictive", "humai-fictif")
                qid = conn.execute("INSERT INTO question (dossier_id, texte, posee_par, etat_rattachement) "
                                   "VALUES (%s, 'Trésorerie fictive ?', 'client-fictif', 'a_rattacher') RETURNING id", (PID,)).fetchone()["id"]
                eid = conn.execute("INSERT INTO echange (dossier_id, humai_id, debut) "
                                   "VALUES (%s, 'humai-fictif', now()) RETURNING id", (PID,)).fetchone()["id"]
                conn.execute("INSERT INTO echange_question VALUES (%s,%s)", (eid, qid))
                # Décaler la séquence : les identifiants locaux ne doivent pas être envoyés tels quels.
                conn.execute("SELECT setval(pg_get_serial_sequence('compte_rendu', 'id'), 500, true)")
                conn.commit()
            self.liaison.echange_id = eid
            self.liaison.questions_traitees = [{"question_id": qid, "reponse": "partielle"}]
            self.liaison.save()
            with patch.object(dossier_api, "connexion", connexion), TestClient(dossier_api.app) as api:
                def transport(request):
                    resultat = api.request(request.method, request.url.path, content=request.content,
                                           headers={"X-Humai-Id": "humai-fictif", "Content-Type": "application/json"})
                    return httpx.Response(resultat.status_code, content=resultat.content)
                @contextmanager
                def dossier_reel(liaison):
                    client = ClientDossier("P3b réel en test", "http://test.invalid", transport=httpx.MockTransport(transport))
                    try:
                        yield client
                    finally:
                        client.fermer()
                with patch("compte_rendu.adaptateurs.service_dossier", dossier_reel):
                    publie = self.publier()
                    cr = CompteRendu.objects.get(pk=publie["id"])
                    self.assertEqual(cr.dossier_cr_id, 501)
                    suite = self.action(publie, "nouvelle-version")
                    self.assertEqual(suite.status_code, 201, suite.data)
                    valide = self.action(suite.data, "valider", confirme=True)
                    self.assertEqual(self.action(valide.data, "publier").status_code, 200)
            with connexion() as conn:
                lignes = conn.execute("SELECT id, version, statut, remplace_cr_id FROM compte_rendu ORDER BY version").fetchall()
                self.assertEqual([(r["id"], r["version"], r["statut"], r["remplace_cr_id"]) for r in lignes],
                                 [(501, 1, "publie", None), (502, 2, "publie", 501)])
                self.assertEqual(conn.execute("SELECT count(*) AS n FROM resume_dossier").fetchone()["n"], 2)
                self.assertEqual(conn.execute("SELECT count(*) AS n FROM cr_question").fetchone()["n"], 2)
        finally:
            with psycopg.connect(**params) as conn:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
