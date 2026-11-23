import json
from datetime import datetime, timezone

import pytest

from dossier import droits as R
from dossier.reprise import construire_vue_reprise
from dossier.rendu import schema_mermaid, vue_en_markdown

MAINTENANT = datetime(2026, 10, 25, tzinfo=timezone.utc)


def vue(donnees, humai):
    return construire_vue_reprise(donnees, R.droits_de(donnees, humai, MAINTENANT), MAINTENANT)


# --- accès ----------------------------------------------------------------------

def test_un_humai_hors_dossier_est_refuse(donnees):
    with pytest.raises(R.AccesRefuse):
        R.droits_de(donnees, "h-inconnu", MAINTENANT)


def test_sans_consentement_du_client_pas_de_reprise(donnees):
    donnees.dossier["consentement_reprise"] = False
    with pytest.raises(R.AccesRefuse):
        R.droits_de(donnees, "h-rep", MAINTENANT)
    assert R.droits_de(donnees, "h-ref", MAINTENANT).role == "referent"  # le référent garde l'accès


def test_acces_expire_ou_pas_encore_commence(donnees):
    donnees.intervenants[1]["fin"] = datetime(2026, 10, 24, tzinfo=timezone.utc)
    with pytest.raises(R.AccesRefuse):
        R.droits_de(donnees, "h-rep", MAINTENANT)
    with pytest.raises(R.AccesRefuse):
        R.droits_de(donnees, "h-ponc", datetime(2026, 10, 2, tzinfo=timezone.utc))


# --- ce que voit le 2e HumAI ----------------------------------------------------------

def test_le_2e_humai_ne_voit_que_les_cr_publies_et_la_derniere_version(donnees):
    v = vue(donnees, "h-rep")
    assert [c["id"] for c in v["cr_publies"]] == [12, 13]
    assert v["cr_publies"][0]["versions_precedentes"][0]["id"] == 11
    texte = json.dumps(v, ensure_ascii=False, default=str)
    assert "BROUILLON" not in texte
    assert "FAUSSE" not in texte  # l'ancienne version n'est qu'un lien, pas dans le résumé
    assert v["non_visible"]["cr"] == 1


def test_le_referent_voit_aussi_les_brouillons(donnees):
    dr = R.droits_de(donnees, "h-ref", MAINTENANT)
    assert R.voit_cr(dr, donnees, donnees.cr(14))
    assert not R.voit_cr(R.droits_de(donnees, "h-rep", MAINTENANT), donnees, donnees.cr(14))


def test_piece_restreinte_et_transcripts_masques(donnees):
    v = vue(donnees, "h-rep")
    assert [p["nom"] for p in v["pieces"]] == ["bilan.pdf", "fiche_poste.pdf"]
    assert "SECRET" not in json.dumps(v, ensure_ascii=False, default=str)
    assert all(e["transcript_ref"] is None for e in v["echanges"])
    assert v["non_visible"] == {"branches": 0, "cr": 1, "pieces": 1, "transcripts": 2}
    # Le référent, avec qui la pièce est partagée, la voit.
    assert any(p["nom"] == "releves_SECRET.pdf" for p in vue(donnees, "h-ref")["pieces"])


def test_le_humai_ponctuel_ne_voit_que_sa_branche(donnees):
    v = vue(donnees, "h-ponc")
    assert [b["titre"] for b in v["branches"]] == ["Recrutement"]
    assert v["cr_publies"] == [] and v["echanges"] == []
    assert [p["nom"] for p in v["pieces"]] == ["fiche_poste.pdf"]
    assert v["rattachements_a_valider"] == []  # question non rattachée : accès complet requis
    texte = json.dumps(v, ensure_ascii=False, default=str)
    for interdit in ("Délai fournisseur", "Version corrigée", "Négocier 45 jours", "Voir la banque"):
        assert interdit not in texte
    assert "Délai fournisseur" not in schema_mermaid(donnees, R.droits_de(donnees, "h-ponc", MAINTENANT))


# --- contenu de la vue de reprise --------------------------------------------------

def test_questions_ouvertes_et_points_en_suspens(donnees):
    v = vue(donnees, "h-rep")
    ouvertes = {q["question_id"]: q["statut"] for q in v["questions_ouvertes"]}
    assert ouvertes == {2: "partielle", 3: "ouverte", 4: "ouverte"}  # Q1 répondue par le CR 12
    assert [p["texte"] for p in v["points_en_suspens"]] == ["Voir la banque"]
    assert v["rattachements_a_valider"][0]["propositions"][0]["question_id"] == 2
    assert [e["cr_id"] for e in v["prochaines_etapes"]] == [12, 13]


def test_question_close_n_est_plus_ouverte(donnees):
    donnees.question(3)["close_le"] = MAINTENANT
    assert 3 not in {q["question_id"] for q in vue(donnees, "h-rep")["questions_ouvertes"]}


def test_resume_construit_depuis_les_cr_publies(donnees):
    r = vue(donnees, "h-rep")["resume"]
    assert "Version corrigée" in r["texte"] and "Négocier 45 jours" in r["texte"]
    assert r["base"] == "CR publiés uniquement"


def test_chronologie_ordonnee_et_filtree(donnees):
    ch = vue(donnees, "h-rep")["chronologie"]
    assert [e["date"] for e in ch] == sorted(e["date"] for e in ch)
    assert not any("14" in e["texte"] and e["type"] == "cr_publie" for e in ch)
    ch_p = vue(donnees, "h-ponc")["chronologie"]
    assert {e["type"] for e in ch_p} <= {"dossier_ouvert", "intervenant", "question", "piece"}


def test_rendu_markdown_et_liens_vers_l_origine(donnees):
    md = vue_en_markdown(vue(donnees, "h-rep"))
    assert "/dossiers/D1/cr/12" in md and "/dossiers/D1/pieces/1" in md
    assert "Rattachements à valider" in md
