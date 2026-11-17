import pytest

from kb.anonymizer import ConsentementManquant, anonymiser, preparer_cas
from kb.chunking import decouper


def test_masque_les_donnees_classiques():
    t = "Jeanne Martin, 06 12 34 56 78, jeanne@exemple.fr, 12 rue des Lilas, 69003 Lyon"
    s = anonymiser(t, noms_connus=["Jeanne Martin"]).texte
    for v in ["Jeanne", "Martin", "06 12 34 56 78", "jeanne@exemple.fr", "rue des Lilas", "69003"]:
        assert v not in s


def test_pseudonymes_coherents():
    s = anonymiser("Paul Durand a vu Paul Durand.", noms_connus=["Paul Durand"]).texte
    assert s.count("<PERSONNE_1>") == 2


def test_refus_sans_consentement():
    with pytest.raises(ConsentementManquant):
        preparer_cas({"id": "X", "domaine": "d", "texte": "t", "consentement_reutilisation": False})


def test_empreinte_et_pas_d_id_en_clair():
    cas = preparer_cas({"id": "DOSSIER-42", "domaine": "d", "titre": "t", "texte": "texte",
                        "consentement_reutilisation": True})
    assert "DOSSIER-42" not in str(cas)


def test_decoupage_respecte_la_taille():
    texte = "# Titre\n\n" + "\n\n".join(["Une phrase assez longue pour remplir. " * 10] * 5)
    assert all(len(m) <= 900 for m in decouper(texte, max_chars=800))
