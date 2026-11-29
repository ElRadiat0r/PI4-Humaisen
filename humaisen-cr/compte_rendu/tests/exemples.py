"""Tous les textes et identifiants sont inventés pour les tests."""
from copy import deepcopy

from compte_rendu.schemas import Contexte, Transcript, convertir_brouillon

CID = "11111111-1111-4111-8111-111111111111"
PID = "22222222-2222-4222-8222-222222222222"
AID = "33333333-3333-4333-8333-333333333333"


def transcript_json():
    segments = [
        {"id": 0, "start": 0, "end": 4, "speaker": "client", "text": "Comment prévoir ma trésorerie ?",
         "recording_part": 1, "recording_offset_s": 0},
        {"id": 1, "start": 5, "end": 10, "speaker": "humai",
         "text": "Préparez un tableau hebdomadaire des encaissements et des dépenses.",
         "recording_part": 2, "recording_offset_s": 0},
    ]
    return {"schema_version": 1, "consultation_id": CID, "appointment_id": AID, "project_id": PID,
            "version": 1, "language": "fr", "duration_s": 10, "stt_provider": "sample", "stt_model": "manuel",
            "created_at": "2026-11-20T10:00:00Z", "segments": segments,
            "full_text": " ".join(s["text"] for s in segments)}


def contexte_json():
    return {"dossier": [{"origine": "dossier", "extrait": "Une boutique fictive prépare ses paiements.",
                          "source": {"dossier_id": PID, "element": "description du besoin"}}],
            "corpus": [{"origine": "corpus", "extrait": "Un tableau permet de comparer recettes et dépenses.",
                         "source": {"item_id": 3, "chunk_id": 8, "titre": "Fiche fictive de trésorerie"}}]}


def reponse_ia():
    contexte = contexte_json()
    return {"dossier_id": PID, "consultation_id": CID, "statut": "brouillon_ia",
            "brouillon": {"contexte": contexte["dossier"][0]["extrait"],
                          "question": "Comment prévoir ma trésorerie ?",
                          "reponse_expert": transcript_json()["segments"][1]["text"],
                          "recommandations": ["Lister les recettes et les dépenses."],
                          "prochaines_etapes": ["Préparer le tableau pour la prochaine consultation."],
                          "sources": ["T1", "D1", "C1"]},
            "references": {"T1": {"origine": "dossier", "dossier_id": PID,
                                    "consultation_id": CID, "element": "transcript"},
                           "D1": {"origine": "dossier", "source": contexte["dossier"][0]["source"]},
                           "C1": {"origine": "corpus", "source": contexte["corpus"][0]["source"]}},
            "trace": {"appel_id": "appel-fictif", "fournisseur": "mock", "modele": "fixture",
                      "prompt_version": "brouillon_cr.v1"}}


def cr_fictif():
    contenu, sources, trace = convertir_brouillon(reponse_ia(), Transcript.model_validate(transcript_json()),
                                                Contexte.model_validate(contexte_json()), PID)
    return deepcopy({"id": 101, "dossier_id": PID, "consultation_id": CID, "echange_id": 1,
                     "version": 1, "revision": 1, "remplace_cr_id": None, "statut": "brouillon",
                     "auteur_humai_id": "humai-fictif", "valide_par": None, "valide_le": None,
                     "publie_le": None, "questions_traitees": [{"question_id": 1, "reponse": "partielle"}],
                     "contenu": contenu, "sources": sources, "trace": trace})
