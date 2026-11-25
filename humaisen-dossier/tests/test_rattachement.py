from dossier.rattachement import Candidat, decider, scorer, texte_pour_rattachement

S_N, M_A = 0.40, 0.25


def c(qid, branche, score):
    return Candidat(qid, branche, f"question {qid}", score)


def test_aucune_question_precedente_donne_une_nouvelle_branche():
    assert decider([], S_N, M_A).mode == "nouvelle_branche"


def test_score_trop_bas_donne_une_nouvelle_branche():
    d = decider([c(1, 1, 0.35), c(2, 2, 0.20)], S_N, M_A)
    assert d.mode == "nouvelle_branche" and d.branche_id is None and not d.liens


def test_branche_qui_se_detache_est_rattachee_automatiquement():
    d = decider([c(1, 1, 0.72), c(2, 1, 0.60), c(3, 2, 0.30)], S_N, M_A)
    assert d.mode == "auto" and d.branche_id == 1
    assert [(l.question_liee_id, l.type, l.statut) for l in d.liens] == [(1, "suite", "accepte")]


def test_l_option_nouvelle_branche_compte_comme_concurrente():
    # Une seule branche, score 0.55 : seulement 0.15 devant « nouvelle branche » (0.40) → doute.
    d = decider([c(1, 1, 0.55)], S_N, M_A)
    assert d.mode == "a_valider" and d.branche_id is None
    assert d.liens[0].statut == "propose"


def test_deux_branches_proches_le_humai_choisit():
    d = decider([c(1, 1, 0.70), c(3, 2, 0.66)], S_N, M_A)
    assert d.mode == "a_valider"
    assert {l.question_liee_id for l in d.liens if l.type == "suite"} == {1, 3}
    assert all(l.statut == "propose" for l in d.liens)


def test_rattachement_possible_vers_une_autre_branche_avec_voir_aussi_propose():
    # Branche 2 nettement liée elle aussi (0.66 - 0.40 >= 0.25) mais loin derrière la 1.
    d = decider([c(1, 1, 0.95), c(3, 2, 0.66)], S_N, M_A)
    assert d.mode == "auto" and d.branche_id == 1
    va = [l for l in d.liens if l.type == "voir_aussi"]
    assert [(l.question_liee_id, l.statut) for l in va] == [(3, "propose")]  # jamais accepté seul


def test_scorer_classe_par_similarite(encodeur):
    existantes = [{"id": 1, "branche_id": 1, "texte": "découvert à la banque"},
                  {"id": 2, "branche_id": 2, "texte": "embaucher un vendeur"}]
    cands = scorer("Quel contrat pour embaucher ?", existantes, encodeur)
    assert cands[0].question_id == 2 and cands[0].score > cands[1].score
    assert all("embedding" in q for q in existantes)  # mis en cache


def test_texte_de_rattachement_inclut_seulement_le_cr_publie_courant(donnees):
    t1 = texte_pour_rattachement(donnees, donnees.question(1))
    assert "Version corrigée" in t1 and "Reco du CR 12" in t1 and "Voir la banque" in t1
    assert "FAUSSE" not in t1  # version remplacée
    t2 = texte_pour_rattachement(donnees, donnees.question(2))
    assert "BROUILLON" not in t2  # brouillon jamais utilisé
