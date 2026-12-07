"""Intégration avec la passerelle (personne 2) et le module dossier (personne 3b)."""
import sys
from pathlib import Path

import pytest

from kb import config, search as search_mod
from kb.embeddings import HashingEmbeddings, identifiant

PASSERELLE = Path(__file__).resolve().parents[2] / "humaisen-ia"


class _FauxModele:
    name, fournisseur, modele, dim = "passerelle", "demo", "hachage-v1", 384


def _faux_resultats(n):
    return [{"origine": "corpus", "type": "ressource", "extrait": "x" * 20000, "score": 0.03,
             "similarite": 0.7, "source": {"item_id": i + 1, "chunk_id": i + 1, "titre": f"Fiche {i}",
                                           "source": "s", "auteur": None, "date": None, "url": None,
                                           "domaine": "finance_pme"}} for i in range(n)]


@pytest.fixture
def faux_search(monkeypatch):
    appels = []

    def faux(requete, k=5, domaine=None, **kw):
        appels.append({"requete": requete, "k": k, "domaine": domaine})
        return _faux_resultats(k)
    monkeypatch.setattr(search_mod, "search", faux)
    return appels


DOSSIER = {"id": "DOSSIER-2026-042", "description": "Découvert chaque fin de mois.", "domaine": "finance_pme",
           "pieces": [{"nom": f"piece_{i}.pdf", "texte": "y" * 20000} for i in range(30)]}


def test_meme_dimension_autre_modele_est_detecte():
    assert identifiant(HashingEmbeddings()) != identifiant(_FauxModele())
    assert HashingEmbeddings.dim == _FauxModele.dim


def test_contexte_respecte_les_limites_de_la_passerelle(faux_search):
    ctx = search_mod.contexte_pour_cr({**DOSSIER, "transcript": "T" * 50000}, k=50)
    assert len(ctx["dossier"]) == config.MAX_EXTRAITS_DOSSIER
    assert len(ctx["corpus"]) == config.MAX_EXTRAITS_CORPUS
    assert all(len(e["extrait"]) <= config.EXTRAIT_MAX_CHARS for e in ctx["dossier"] + ctx["corpus"])
    # le transcript n'est pas recopié dans le dossier (la passerelle le reçoit à part)
    assert not any("transcript" in e["source"]["element"] for e in ctx["dossier"])
    assert all(e["source"]["dossier_id"] == DOSSIER["id"] for e in ctx["dossier"])


def test_search_ignore_requete_vide_et_domaine_indetermine(monkeypatch):
    assert search_mod.search("   ") == []
    vu = {}

    class Arret(Exception):
        pass

    def connexion_espion():
        raise Arret
    monkeypatch.setattr(search_mod, "connexion", connexion_espion)
    monkeypatch.setattr(search_mod, "initialiser_schema", lambda *a: vu.setdefault("ok", True))
    with pytest.raises(Arret):  # on s'arrête juste avant la base : la requête a passé les filtres
        search_mod.search("trésorerie", domaine="indetermine")


@pytest.mark.skipif(not (PASSERELLE / "passerelle" / "schemas.py").exists(), reason="humaisen-ia absent")
def test_demande_cr_valide_le_schema_de_la_passerelle(faux_search):
    sys.path.insert(0, str(PASSERELLE))
    from passerelle.schemas import DemandeCR

    corps = search_mod.demande_cr(DOSSIER, "CONSULT-1", "Comment éviter le découvert ?", "Transcript…", k=5)
    demande = DemandeCR.model_validate(corps)
    assert len(demande.corpus) == 5 and demande.dossier[0].source["element"] == "description du besoin"
