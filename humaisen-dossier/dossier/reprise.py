"""Vue de reprise : ce que voit un HumAI qui reprend (ou rejoint) un dossier.

Objectif : qu'il puisse continuer sans faire répéter le client. La vue contient
- le résumé du dossier (construit uniquement à partir des CR publiés) ;
- les questions encore ouvertes et les points laissés en suspens par les CR ;
- les prochaines étapes annoncées dans les CR ;
- les branches et leurs questions, avec leurs liens ;
- les CR publiés (dernière version), avec lien vers le CR et ses anciennes versions ;
- les pièces, avec lien vers la pièce d'origine ;
- la chronologie du dossier ;
- le nombre d'éléments masqués par ses droits (sans leur contenu).

Tout est filtré par `droits` : rien de ce qu'il n'a pas le droit de voir n'y figure.
Module pur (pas d'accès base) : `depot.vue_reprise` charge le dossier et l'appelle.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import droits as R
from .modeles import DonneesDossier, _date, iso
from .resume import ResumeurExtractif

NOMS_STATUT = {"repondue": "répondue", "partielle": "réponse partielle", "ouverte": "ouverte", "close": "close"}


def lien_cr(dossier_id: str, cr_id: int) -> str:
    return f"/dossiers/{dossier_id}/cr/{cr_id}"


def lien_piece(dossier_id: str, piece_id: int) -> str:
    return f"/dossiers/{dossier_id}/pieces/{piece_id}"


def construire_vue_reprise(d: DonneesDossier, dr: R.Droits, maintenant: datetime | None = None) -> dict:
    did = d.dossier["id"]
    maintenant = maintenant or datetime.now(timezone.utc)

    branches = [b for b in d.branches if R.voit_branche(dr, b["id"])]
    questions = [q for q in d.questions if R.voit_question(dr, q)]
    qids = {q["id"] for q in questions}
    crs_courants = [c for c in d.crs_courants() if R.voit_cr(dr, d, c)]
    echanges = [e for e in d.echanges if R.voit_echange(dr, d, e)]
    pieces = [p for p in d.pieces if R.voit_piece(dr, d, p)]

    # Questions ouvertes (bonus « questions restées sans réponse »).
    ouvertes = []
    for q in questions:
        s = d.statut_question(q)
        if s in ("ouverte", "partielle"):
            ouvertes.append({
                "question_id": q["id"], "texte": q["texte"], "statut": s,
                "branche": (d.branche(q["branche_id"]) or {}).get("titre"),
                "posee_le": iso(q["posee_le"]),
                "raison": "réponse partielle dans un CR publié" if s == "partielle"
                          else ("rattachement à valider" if q["branche_id"] is None else "aucun CR publié n'y répond"),
            })

    points_en_suspens, prochaines_etapes = [], []
    for c in crs_courants:
        for p in c["contenu"].get("points_en_suspens", []):
            points_en_suspens.append({"texte": p, "cr_id": c["id"], "depuis": iso(c["publie_le"]),
                                      "lien_cr": lien_cr(did, c["id"])})
        for e in c["contenu"].get("prochaines_etapes", []):
            etape = e if isinstance(e, dict) else {"action": e}
            prochaines_etapes.append({**etape, "cr_id": c["id"]})

    rattachements = []
    for q in questions:
        if q["etat_rattachement"] != "a_rattacher":
            continue
        props = [l for l in d.liens if l["question_id"] == q["id"] and l["statut"] == "propose"]
        rattachements.append({
            "question_id": q["id"], "texte": q["texte"],
            "propositions": [{"question_id": l["question_liee_id"], "type": l["type"], "score": l["score"],
                              "texte": (d.question(l["question_liee_id"]) or {}).get("texte")}
                             for l in props if l["question_liee_id"] in qids],
        })

    vue = {
        "dossier": {k: iso(v) if k == "cree_le" else v for k, v in d.dossier.items()},
        "lecteur": {"humai_id": dr.humai_id, "nom": d.nom_humai(dr.humai_id), "role": dr.role,
                    "perimetre": "tout le dossier" if dr.tout_le_dossier
                    else [b["titre"] for b in branches]},
        "genere_le": iso(maintenant),
        "resume": _resume(d, dr),
        "chiffres": {
            "questions": len(questions),
            "repondues": sum(d.statut_question(q) == "repondue" for q in questions),
            "ouvertes": len(ouvertes),
            "echanges": len(echanges),
            "cr_publies": len(crs_courants),
        },
        "questions_ouvertes": ouvertes,
        "points_en_suspens": points_en_suspens,
        "prochaines_etapes": prochaines_etapes,
        "rattachements_a_valider": rattachements,
        "branches": [_branche(d, b, questions, crs_courants) for b in branches],
        "cr_publies": [_cr(d, c) for c in crs_courants],
        "echanges": [_echange(d, dr, e) for e in sorted(echanges, key=lambda e: _date(e["debut"]))],
        "pieces": [_piece(d, p) for p in sorted(pieces, key=lambda p: _date(p["ajoutee_le"]))],
        "non_visible": {
            "branches": len(d.branches) - len(branches),
            "cr": sum(1 for c in d.crs if not R.voit_cr(dr, d, c)),
            "pieces": len(d.pieces) - len(pieces),
            "transcripts": sum(1 for e in echanges if e.get("transcript_ref") and not R.voit_transcript(dr, d, e)),
        },
        "chronologie": chronologie(d, dr),
    }
    return vue


def _resume(d: DonneesDossier, dr: R.Droits) -> dict:
    """Résumé enregistré (le plus récent) ou calculé à la volée, filtré par branche."""
    if d.resume:
        parties, methode, date = d.resume["parties"], d.resume["methode"], iso(d.resume["genere_le"])
    else:
        parties, methode, date = ResumeurExtractif().resumer(d), "extractif", None
    visibles = [p for p in parties if R.voit_branche(dr, p["branche_id"])]
    intro = f"Dossier « {d.dossier['titre']} » ouvert le {_date(d.dossier['cree_le']).strftime('%d/%m/%Y')}. "
    intro += f"Besoin initial : {d.dossier['description']}"
    return {
        "texte": "\n".join([intro, *[f"{p['titre']} — {p['texte']}" for p in visibles]]),
        "parties": visibles,
        "methode": methode,
        "a_jour_au": date,
        "base": "CR publiés uniquement",
    }


def _branche(d: DonneesDossier, b: dict, questions: list[dict], crs: list[dict]) -> dict:
    qids_visibles = {q["id"] for q in questions}
    qs = sorted((q for q in questions if q["branche_id"] == b["id"]), key=lambda q: _date(q["posee_le"]))
    return {
        "id": b["id"], "titre": b["titre"],
        "questions": [{
            "id": q["id"], "texte": q["texte"], "posee_le": iso(q["posee_le"]), "posee_par": q["posee_par"],
            "statut": d.statut_question(q),
            "cr_ids": [c["id"] for c in crs if q["id"] in d.questions_du_cr(c)],
            "liens": [{"question_id": l["question_liee_id"], "type": l["type"]}
                      for l in d.liens if l["question_id"] == q["id"] and l["statut"] == "accepte"
                      and l["question_liee_id"] in qids_visibles],
        } for q in qs],
    }


def _cr(d: DonneesDossier, c: dict) -> dict:
    ct = c["contenu"]
    did = d.dossier["id"]
    return {
        "id": c["id"], "version": c["version"],
        "versions_precedentes": [{"id": v, "lien": lien_cr(did, v)} for v in d.versions_precedentes(c)],
        "echange_id": c["echange_id"],
        "questions": [{"question_id": q, "reponse": r} for q, r in d.questions_du_cr(c).items()],
        "humai": d.nom_humai(c["auteur_humai_id"]),
        "valide_par": d.nom_humai(c["valide_par"]), "valide_le": iso(c["valide_le"]),
        "publie_le": iso(c["publie_le"]),
        "reponse_expert": ct.get("reponse_expert"),
        "recommandations": ct.get("recommandations", []),
        "sources": ct.get("sources", []),
        "lien": lien_cr(did, c["id"]),
    }


def _echange(d: DonneesDossier, dr: R.Droits, e: dict) -> dict:
    return {
        "id": e["id"], "humai": d.nom_humai(e["humai_id"]), "debut": iso(e["debut"]), "fin": iso(e.get("fin")),
        "questions": d.questions_de_l_echange(e["id"]),
        "transcript_ref": e.get("transcript_ref") if R.voit_transcript(dr, d, e) else None,
    }


def _piece(d: DonneesDossier, p: dict) -> dict:
    return {
        "id": p["id"], "nom": p["nom"], "type": p.get("type_piece"), "ajoutee_par": d.nom_humai(p["ajoutee_par"]),
        "ajoutee_le": iso(p["ajoutee_le"]), "question_id": p.get("question_id"), "echange_id": p.get("echange_id"),
        "lien": lien_piece(d.dossier["id"], p["id"]),
    }


def chronologie(d: DonneesDossier, dr: R.Droits) -> list[dict]:
    """Tout ce qui s'est passé dans le dossier, dans l'ordre (bonus « vue chronologique »)."""
    ev = [{"date": d.dossier["cree_le"], "type": "dossier_ouvert", "texte": f"Ouverture du dossier : {d.dossier['titre']}"}]
    for i in d.intervenants:
        if dr.tout_le_dossier or i["humai_id"] == dr.humai_id:
            ev.append({"date": i["debut"], "type": "intervenant",
                       "texte": f"{i.get('nom_affiche') or i['humai_id']} rejoint le dossier ({i['role']})"})
    for q in d.questions:
        if R.voit_question(dr, q):
            b = d.branche(q["branche_id"])
            ou = f" → branche « {b['titre']} »" if b else " → rattachement à valider"
            ev.append({"date": q["posee_le"], "type": "question", "ref": q["id"],
                       "texte": f"Question {q['id']} : {q['texte']}{ou}"})
        if q.get("close_le") and R.voit_question(dr, q):
            ev.append({"date": q["close_le"], "type": "question_close", "ref": q["id"],
                       "texte": f"Question {q['id']} close : {q.get('motif_cloture') or ''}".strip()})
    for l in d.liens:
        q = d.question(l["question_id"])
        liee = d.question(l["question_liee_id"])
        if l["origine"] == "humai" and l.get("decide_le") and q and liee and R.voit_question(dr, q) and R.voit_question(dr, liee):
            verbe = "confirme" if l["statut"] == "accepte" else "écarte"
            ev.append({"date": l["decide_le"], "type": "rattachement", "ref": q["id"],
                       "texte": f"{d.nom_humai(l['decide_par'])} {verbe} le lien entre la question {q['id']} "
                                f"et la question {l['question_liee_id']} ({l['type'].replace('_', ' ')})"})
    for e in d.echanges:
        if R.voit_echange(dr, d, e):
            qs = d.questions_de_l_echange(e["id"])
            ev.append({"date": e["debut"], "type": "echange", "ref": e["id"],
                       "texte": f"Échange {e['id']} avec {d.nom_humai(e['humai_id'])} "
                                f"({'question' if len(qs) == 1 else 'questions'} {', '.join(map(str, qs))})"})
    for p in d.pieces:
        if R.voit_piece(dr, d, p):
            ev.append({"date": p["ajoutee_le"], "type": "piece", "ref": p["id"], "texte": f"Pièce ajoutée : {p['nom']}"})
    for c in d.crs:
        if c["statut"] == "publie" and R.voit_cr(dr, d, c):
            quoi = f"CR {c['id']} publié" if c["version"] == 1 else f"CR {c['id']} publié (version {c['version']}, corrige le CR {c['remplace_cr_id']})"
            ev.append({"date": c["publie_le"], "type": "cr_publie", "ref": c["id"],
                       "texte": f"{quoi}, validé par {d.nom_humai(c['valide_par'])}"})
    ev.sort(key=lambda x: _date(x["date"]))
    return [{**x, "date": iso(x["date"])} for x in ev]
