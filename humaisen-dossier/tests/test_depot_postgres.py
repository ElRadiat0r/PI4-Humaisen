"""Tests sur une vraie base PostgreSQL (sautés si DOSSIER_TEST_DATABASE_URL est injoignable)."""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from dossier import depot
from dossier import droits as R
from dossier.demo import jouer

SCENARIO = json.loads((Path(__file__).parent.parent / "data" / "dossier_fictif.json").read_text(encoding="utf-8"))
DID = SCENARIO["dossier"]["id"]


def _dossier(conn, consentement=True):
    depot.creer_dossier(conn, "D-T", "client-t", "Test", "Besoin", "h-ref", "Référente", consentement_reprise=consentement)


def _cr(eid, qid, statut="publie", **kw):
    now = datetime.now(timezone.utc)
    base = {"dossier_id": "D-T", "echange_id": eid, "statut": statut, "auteur_humai_id": "h-ref",
            "questions_traitees": [{"question_id": qid, "reponse": "complete"}],
            "contenu": {"reponse_expert": "Réponse.", "recommandations": ["Faire X"]}}
    if statut in ("valide", "publie"):
        base |= {"valide_par": "h-ref", "valide_le": now}
    return base | kw


# --- scénario complet : deux échanges, deux CR validés, reprise par un 2e HumAI ------------

def test_scenario_complet_du_dossier_fictif(conn, encodeur):
    r = jouer(conn, SCENARIO, encodeur=encodeur, ecrire=False, bavard=False)
    ids = r["ids"]
    v = r["vues"]["humai-haddad"]

    assert v["chiffres"]["echanges"] == 2 and v["chiffres"]["cr_publies"] == 2
    assert [c["id"] for c in v["cr_publies"]] == [102, 103]
    assert v["cr_publies"][0]["versions_precedentes"][0]["id"] == 101
    assert all(c["valide_par"] == "Hélène Garnier" and c["valide_le"] for c in v["cr_publies"])
    # Ce qui ne doit pas sortir : brouillon, pièce restreinte, transcripts.
    texte = json.dumps(v, ensure_ascii=False)
    assert "affacturage" not in texte and "releves_bancaires" not in texte
    assert all(e["transcript_ref"] is None for e in v["echanges"])
    assert v["non_visible"]["cr"] == 1 and v["non_visible"]["pieces"] == 1
    # Q3 (recrutement) et Q4 restent ouvertes, le point en suspens du CR 102 est remonté.
    ouvertes = {q["question_id"] for q in v["questions_ouvertes"]}
    assert {ids["Q3"], ids["Q4"]} <= ouvertes and ids["Q1"] not in ouvertes
    assert any("torréfacteur" in p["texte"] for p in v["points_en_suspens"])

    # La juriste ponctuelle ne voit que la branche de Q3.
    vl = r["vues"]["humai-lefevre"]
    assert {q["id"] for b in vl["branches"] for q in b["questions"]} == {ids["Q3"]}
    assert vl["cr_publies"] == [] and "trésorerie" not in json.dumps(vl["branches"], ensure_ascii=False).lower()

    # Résumé recalculé à chaque publication (101, 102, 103) et accès journalisés.
    assert conn.execute("SELECT count(*) AS n FROM resume_dossier WHERE dossier_id=%s", (DID,)).fetchone()["n"] == 3
    assert conn.execute("SELECT count(*) AS n FROM journal_acces WHERE dossier_id=%s", (DID,)).fetchone()["n"] == 2


# --- rattachement en base ----------------------------------------------------------------------

def test_poser_question_auto_doute_et_nouvelle_branche(conn, encodeur):
    _dossier(conn)
    q1 = depot.poser_question(conn, "D-T", "Découvert à la banque chaque mois", "client-t", "Trésorerie", encodeur)
    assert q1["decision"]["mode"] == "nouvelle_branche"
    q2 = depot.poser_question(conn, "D-T", "Délai de paiement du fournisseur ?", "client-t", encodeur=encodeur)
    assert q2["decision"]["mode"] == "auto" and q2["branche_id"] == q1["branche_id"]
    q3 = depot.poser_question(conn, "D-T", "Comment protéger ma marque ?", "client-t", "Marque", encodeur)
    assert q3["decision"]["mode"] == "nouvelle_branche" and q3["branche_id"] != q1["branche_id"]
    # Mélange de deux thèmes → doute, la question attend le HumAI.
    q4 = depot.poser_question(conn, "D-T", "Prêt bancaire pour protéger la marque ?", "client-t", encodeur=encodeur)
    assert q4["decision"]["mode"] == "a_valider" and q4["branche_id"] is None
    ligne = conn.execute("SELECT etat_rattachement FROM question WHERE id=%s", (q4["question_id"],)).fetchone()
    assert ligne["etat_rattachement"] == "a_rattacher"

    # Le HumAI choisit la branche « Marque » : lien accepté, les autres propositions refusées.
    depot.decider_rattachement(conn, q4["question_id"], "h-ref", q3["question_id"])
    liens = conn.execute("SELECT question_liee_id, statut, origine FROM lien_question WHERE question_id=%s AND type='suite'",
                         (q4["question_id"],)).fetchall()
    assert {(l["question_liee_id"], l["statut"]) for l in liens} >= {(q3["question_id"], "accepte")}
    assert all(l["statut"] == "refuse" for l in liens if l["question_liee_id"] != q3["question_id"])
    assert conn.execute("SELECT branche_id FROM question WHERE id=%s", (q4["question_id"],)).fetchone()["branche_id"] \
        == q3["branche_id"]


def test_seul_un_intervenant_decide_un_rattachement(conn, encodeur):
    _dossier(conn)
    q = depot.poser_question(conn, "D-T", "Découvert", "client-t", "Trésorerie", encodeur)
    with pytest.raises(R.AccesRefuse):
        depot.decider_rattachement(conn, q["question_id"], "h-intrus", None, "Autre")


def test_publication_invalide_le_cache_d_embedding(conn, encodeur):
    _dossier(conn)
    q = depot.poser_question(conn, "D-T", "Découvert", "client-t", "Trésorerie", encodeur)["question_id"]
    e = depot.ajouter_echange(conn, "D-T", "h-ref", datetime.now(timezone.utc), [q])
    assert conn.execute("SELECT embedding FROM question WHERE id=%s", (q,)).fetchone()["embedding"] is not None
    depot.ranger_cr(conn, _cr(e, q))
    assert conn.execute("SELECT embedding FROM question WHERE id=%s", (q,)).fetchone()["embedding"] is None


# --- règles sur les CR et les droits -----------------------------------------------------------

def test_cr_publie_doit_etre_valide_et_ne_se_modifie_pas(conn, encodeur):
    _dossier(conn)
    q = depot.poser_question(conn, "D-T", "Découvert", "client-t", "Trésorerie", encodeur)["question_id"]
    e = depot.ajouter_echange(conn, "D-T", "h-ref", datetime.now(timezone.utc), [q])
    with pytest.raises(depot.Invalide):
        depot.ranger_cr(conn, _cr(e, q) | {"valide_par": None})
    cid = depot.ranger_cr(conn, _cr(e, q, id=500))["cr_id"]
    with pytest.raises(depot.Invalide):
        depot.ranger_cr(conn, _cr(e, q, statut="en_correction", id=cid))
    # La correction passe par une nouvelle version qui remplace l'ancienne.
    depot.ranger_cr(conn, _cr(e, q, id=501, version=2, remplace_cr_id=cid))
    d = depot.charger(conn, "D-T")
    assert [c["id"] for c in d.crs_courants()] == [501] and d.versions_precedentes(d.cr(501)) == [500]


def test_cr_doit_pointer_vers_un_echange_et_des_questions_du_dossier(conn, encodeur):
    _dossier(conn)
    depot.creer_dossier(conn, "D-AUTRE", "c2", "Autre", "Besoin", "h-ref")
    q = depot.poser_question(conn, "D-T", "Découvert", "client-t", "Trésorerie", encodeur)["question_id"]
    q_autre = depot.poser_question(conn, "D-AUTRE", "Découvert", "c2", "T", encodeur)["question_id"]
    e = depot.ajouter_echange(conn, "D-T", "h-ref", datetime.now(timezone.utc), [q])
    with pytest.raises(depot.Invalide):
        depot.ranger_cr(conn, _cr(e, q_autre))
    with pytest.raises(depot.Invalide):
        depot.ranger_cr(conn, _cr(e, q) | {"questions_traitees": []})


def test_pas_de_reprise_sans_consentement(conn):
    _dossier(conn, consentement=False)
    with pytest.raises(R.AccesRefuse):
        depot.ajouter_intervenant(conn, "D-T", "h-rep", "reprise", "admin")


def test_vue_reprise_refusee_hors_dossier(conn):
    _dossier(conn)
    with pytest.raises(R.AccesRefuse):
        depot.vue_reprise(conn, "D-T", "h-intrus")
