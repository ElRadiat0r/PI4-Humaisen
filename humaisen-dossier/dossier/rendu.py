"""Rendus lisibles : la vue de reprise en Markdown, et le schéma d'un dossier en Mermaid.

Le frontend affichera le JSON à sa façon ; ces rendus servent pour la démo,
la ligne de commande et comme maquette de l'écran de reprise.
"""
from __future__ import annotations

from datetime import datetime

from . import droits as R
from .modeles import DonneesDossier, pluriel

STATUTS = {"repondue": "répondue", "partielle": "réponse partielle", "ouverte": "ouverte", "close": "close"}


def _d(v: str | None) -> str:
    return datetime.fromisoformat(v).strftime("%d/%m/%Y") if v else "?"


def vue_en_markdown(v: dict) -> str:
    l = v["lecteur"]
    perim = l["perimetre"] if isinstance(l["perimetre"], str) else "branches " + ", ".join(l["perimetre"])
    out = [
        f"# Reprise du dossier {v['dossier']['id']} — {v['dossier']['titre']}",
        f"*Vue préparée pour {l['nom']} ({l['role']}, {perim}) le {_d(v['genere_le'])}.*",
        "",
        "## Résumé",
        v["resume"]["texte"].replace("\n", "\n\n"),
        "",
        f"*{pluriel(v['chiffres']['questions'], 'question')} dont {v['chiffres']['repondues']} "
        f"répondue(s) et {v['chiffres']['ouvertes']} encore ouverte(s) · {pluriel(v['chiffres']['echanges'], 'échange')} · "
        f"{pluriel(v['chiffres']['cr_publies'], 'CR publié', 'CR publiés')}.*",
    ]
    if v["questions_ouvertes"] or v["points_en_suspens"]:
        out += ["", "## À traiter"]
        out += [f"- **Question {q['question_id']}** ({q['raison']}) : {q['texte']}" for q in v["questions_ouvertes"]]
        out += [f"- Point en suspens ([CR {p['cr_id']}]({p['lien_cr']})) : {p['texte']}" for p in v["points_en_suspens"]]
    if v["rattachements_a_valider"]:
        out += ["", "## Rattachements à valider"]
        for r in v["rattachements_a_valider"]:
            props = " ; ".join(f"{p['type']} de la question {p['question_id']} ({p['score']:.2f})" for p in r["propositions"])
            out.append(f"- Question {r['question_id']} « {r['texte']} » → proposé : {props or 'aucune proposition'}")
    if v["prochaines_etapes"]:
        out += ["", "## Prochaines étapes annoncées"]
        for e in v["prochaines_etapes"]:
            qui = f" — {e['qui']}" if e.get("qui") else ""
            quand = f", avant le {_d(e['echeance'])}" if e.get("echeance") else ""
            out.append(f"- {e['action']}{qui}{quand} (CR {e['cr_id']})")
    out += ["", "## Branches et questions"]
    for b in v["branches"]:
        out.append(f"### {b['titre']}")
        for q in b["questions"]:
            liens = "".join(f" · {x['type'].replace('_', ' ')} Q{x['question_id']}" for x in q["liens"])
            crs = ", ".join(f"CR {c}" for c in q["cr_ids"]) or "pas de CR"
            out.append(f"- **Q{q['id']}** ({_d(q['posee_le'])}, {STATUTS[q['statut']]}, {crs}{liens}) : {q['texte']}")
    out += ["", "## Comptes rendus publiés"]
    if not v["cr_publies"]:
        out += ["Aucun CR publié visible.", ""]
    for c in v["cr_publies"]:
        anc = f", remplace {', '.join('CR ' + str(x['id']) for x in c['versions_precedentes'])}" if c["versions_precedentes"] else ""
        out += [f"### [CR {c['id']}]({c['lien']}) — version {c['version']}{anc}",
                f"Échange {c['echange_id']} avec {c['humai']} · validé par {c['valide_par']} le {_d(c['valide_le'])}",
                "", c["reponse_expert"] or ""]
        out += [f"- {r}" for r in c["recommandations"]]
        out.append("")
    if v["pieces"]:
        out += ["## Pièces"]
        out += [f"- [{p['nom']}]({p['lien']}) — ajoutée le {_d(p['ajoutee_le'])} par {p['ajoutee_par']}" for p in v["pieces"]]
    nv = v["non_visible"]
    if any(nv.values()):
        out += ["", "## Non visible avec vos droits",
                f"{pluriel(nv['branches'], 'branche')}, {nv['cr']} CR (non publiés ou hors périmètre), "
                f"{pluriel(nv['pieces'], 'pièce')}, {pluriel(nv['transcripts'], 'transcript')}. "
                "Demander l'accès au HumAI référent si besoin."]
    out += ["", "## Chronologie"]
    out += [f"- {_d(e['date'])} — {e['texte']}" for e in v["chronologie"]]
    return "\n".join(out) + "\n"


def schema_mermaid(d: DonneesDossier, dr: R.Droits | None = None) -> str:
    """Schéma Mermaid d'un dossier réel : branches, questions, échanges, CR et liens.

    Avec `dr`, seuls les éléments visibles par ce HumAI apparaissent.
    """
    vq = (lambda q: True) if dr is None else (lambda q: R.voit_question(dr, q))
    ve = (lambda e: True) if dr is None else (lambda e: R.voit_echange(dr, d, e))
    vc = (lambda c: True) if dr is None else (lambda c: R.voit_cr(dr, d, c))
    qs = [q for q in d.questions if vq(q)]
    out = ["flowchart TB"]
    for b in d.branches:
        bq = [q for q in qs if q["branche_id"] == b["id"]]
        if not bq:
            continue
        out.append(f'  subgraph B{b["id"]}["Branche : {_m(b["titre"])}"]')
        out += [f'    Q{q["id"]}["Q{q["id"]} · {_m(q["texte"], 45)}"]' for q in bq]
        out.append("  end")
    for q in qs:
        if q["branche_id"] is None:
            out.append(f'  Q{q["id"]}{{{{"Q{q["id"]} · à rattacher : {_m(q["texte"], 40)}"}}}}')
    for e in d.echanges:
        if ve(e):
            out.append(f'  E{e["id"]}(["Échange {e["id"]} · {_m(d.nom_humai(e["humai_id"]))}"])')
            out += [f"  Q{qid} --> E{e['id']}" for qid in d.questions_de_l_echange(e["id"]) if any(q["id"] == qid for q in qs)]
    for c in d.crs:
        if vc(c):
            out.append(f'  CR{c["id"]}[/"CR {c["id"]} v{c["version"]} · {c["statut"]}"/]')
            out.append(f"  E{c['echange_id']} --> CR{c['id']}")
            if c.get("remplace_cr_id") and d.cr(c["remplace_cr_id"]) and vc(d.cr(c["remplace_cr_id"])):
                out.append(f"  CR{c['remplace_cr_id']} -. corrigé par .-> CR{c['id']}")
    ids = {q["id"] for q in qs}
    for l in d.liens:
        if l["statut"] == "refuse" or l["question_id"] not in ids or l["question_liee_id"] not in ids:
            continue
        lib = "suite" if l["type"] == "suite" else "voir aussi"
        if l["statut"] == "propose":
            lib += " ?"
        fleche = "-->" if l["statut"] == "accepte" and l["type"] == "suite" else "-.->"
        out.append(f"  Q{l['question_liee_id']} {fleche}|{lib}| Q{l['question_id']}")
    return "\n".join(out) + "\n"


def _m(t: str, n: int = 60) -> str:
    t = t.replace('"', "'").replace("\n", " ")
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"
