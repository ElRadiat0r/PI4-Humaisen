import os
import re
import unicodedata
from datetime import datetime, timezone

import psycopg
import pytest

from dossier.modeles import DonneesDossier

# Base de test : jamais la base de travail, elle est vidée à chaque test.
TEST_URL = os.getenv("DOSSIER_TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/humaisen_test")


class EncodeurThemes:
    """Encodeur de test, déterministe et sans modèle : un axe par thème.

    Deux textes du même thème ont une similarité proche de 1, de thèmes différents
    proche de 0 : on maîtrise ainsi les cas auto / à valider / nouvelle branche.
    """
    THEMES = [
        r"tresor|decouvert|paiement|fournisseur|banque|pret|delai",
        r"embauch|contrat|salarie|vendeur|recrut",
        r"marque|logo|nom commercial",
        r"instagram|reseau|client|fideli",
    ]

    def embed(self, textes):
        out = []
        for t in textes:
            t = "".join(c for c in unicodedata.normalize("NFKD", t.lower()) if not unicodedata.combining(c))
            v = [float(len(re.findall(m, t))) for m in self.THEMES] + [0.3]  # petit axe commun
            out.append(v)
        return out


@pytest.fixture
def encodeur():
    return EncodeurThemes()


@pytest.fixture(scope="session")
def base_disponible() -> bool:
    try:
        psycopg.connect(TEST_URL, connect_timeout=3).close()
        return True
    except psycopg.OperationalError:
        return False


@pytest.fixture
def conn(base_disponible):
    if not base_disponible:
        pytest.skip(f"PostgreSQL de test indisponible ({TEST_URL}) : définir DOSSIER_TEST_DATABASE_URL")
    from dossier.db import connexion, reinitialiser
    c = connexion(TEST_URL)
    reinitialiser(c)
    yield c
    c.close()


def t(jour: int, heure: int = 9) -> datetime:
    return datetime(2026, 10, jour, heure, tzinfo=timezone.utc)


@pytest.fixture
def donnees() -> DonneesDossier:
    """Petit dossier en mémoire : 2 branches, 3 questions, 2 échanges, 4 CR, 3 pièces, 3 HumAI."""
    def cr(id, eid, statut, version=1, remplace=None, auteur="h-ref", texte="Réponse.", suspens=None, jour=10):
        publie = statut == "publie"
        return {"id": id, "dossier_id": "D1", "echange_id": eid, "version": version, "remplace_cr_id": remplace,
                "statut": statut, "auteur_humai_id": auteur,
                "valide_par": auteur if statut in ("valide", "publie") else None,
                "valide_le": t(jour) if statut in ("valide", "publie") else None,
                "publie_le": t(jour, 10) if publie else None, "cree_le": t(jour),
                "contenu": {"reponse_expert": texte, "recommandations": [f"Reco du CR {id}"],
                            "points_en_suspens": suspens or [],
                            "prochaines_etapes": [{"action": f"Étape du CR {id}", "qui": "client"}]}}

    return DonneesDossier(
        dossier={"id": "D1", "client_id": "client-1", "titre": "Dossier test", "description": "Besoin test.",
                 "domaine": "finance_pme", "statut": "ouvert", "consentement_reprise": True, "cree_le": t(1)},
        intervenants=[
            {"humai_id": "h-ref", "nom_affiche": "Référente", "role": "referent", "branches": None,
             "voir_transcripts": False, "debut": t(1), "fin": None},
            {"humai_id": "h-rep", "nom_affiche": "Reprise", "role": "reprise", "branches": None,
             "voir_transcripts": False, "debut": t(20), "fin": None},
            {"humai_id": "h-ponc", "nom_affiche": "Ponctuel", "role": "ponctuel", "branches": [2],
             "voir_transcripts": False, "debut": t(20), "fin": None},
        ],
        branches=[{"id": 1, "titre": "Trésorerie", "creee_le": t(1)}, {"id": 2, "titre": "Recrutement", "creee_le": t(15)}],
        questions=[
            {"id": 1, "branche_id": 1, "texte": "Pourquoi suis-je à découvert ?", "posee_par": "client-1",
             "posee_le": t(1), "etat_rattachement": "rattachee", "close_le": None},
            {"id": 2, "branche_id": 1, "texte": "Délai fournisseur ?", "posee_par": "client-1",
             "posee_le": t(12), "etat_rattachement": "rattachee", "close_le": None},
            {"id": 3, "branche_id": 2, "texte": "Quel contrat pour un vendeur ?", "posee_par": "client-1",
             "posee_le": t(15), "etat_rattachement": "rattachee", "close_le": None},
            {"id": 4, "branche_id": None, "texte": "Question à classer", "posee_par": "client-1",
             "posee_le": t(21), "etat_rattachement": "a_rattacher", "close_le": None},
        ],
        liens=[
            {"id": 1, "question_id": 2, "question_liee_id": 1, "type": "suite", "statut": "accepte", "origine": "auto",
             "score": 0.7, "decide_par": None, "decide_le": None},
            {"id": 2, "question_id": 4, "question_liee_id": 2, "type": "suite", "statut": "propose", "origine": "auto",
             "score": 0.5, "decide_par": None, "decide_le": None},
        ],
        echanges=[
            {"id": 1, "humai_id": "h-ref", "debut": t(5), "fin": t(5, 10), "transcript_ref": "tr/1"},
            {"id": 2, "humai_id": "h-ref", "debut": t(13), "fin": t(13, 10), "transcript_ref": "tr/2"},
        ],
        echange_questions=[{"echange_id": 1, "question_id": 1}, {"echange_id": 2, "question_id": 2}],
        pieces=[
            {"id": 1, "nom": "bilan.pdf", "ajoutee_par": "client-1", "ajoutee_le": t(1), "question_id": 1,
             "echange_id": None, "visibilite": "dossier", "partagee_avec": [], "type_piece": "bilan"},
            {"id": 2, "nom": "releves_SECRET.pdf", "ajoutee_par": "client-1", "ajoutee_le": t(1), "question_id": 1,
             "echange_id": None, "visibilite": "restreinte", "partagee_avec": ["h-ref"], "type_piece": None},
            {"id": 3, "nom": "fiche_poste.pdf", "ajoutee_par": "client-1", "ajoutee_le": t(15), "question_id": 3,
             "echange_id": None, "visibilite": "dossier", "partagee_avec": [], "type_piece": None},
        ],
        crs=[
            cr(11, 1, "publie", texte="Ancienne version FAUSSE.", jour=6),
            cr(12, 1, "publie", version=2, remplace=11, texte="Version corrigée.", suspens=["Voir la banque"], jour=7),
            cr(13, 2, "publie", texte="Négocier 45 jours.", jour=14),
            cr(14, 2, "brouillon", texte="BROUILLON confidentiel.", jour=16),
        ],
        cr_questions=[
            {"cr_id": 11, "question_id": 1, "reponse": "complete"},
            {"cr_id": 12, "question_id": 1, "reponse": "complete"},
            {"cr_id": 13, "question_id": 2, "reponse": "partielle"},
            {"cr_id": 14, "question_id": 2, "reponse": "complete"},
        ],
    )
