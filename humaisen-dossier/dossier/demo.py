"""Joue le scénario du dossier fictif de bout en bout et écrit les vues de reprise.

    python -m dossier.demo data/dossier_fictif.json --reset

Scénario (test commun 3a/3b) : une question, un échange, un CR publié puis corrigé,
une nouvelle question rattachée, un 2e échange et son CR, une question sur un autre
sujet, puis la reprise du dossier par un autre HumAI (et une juriste ponctuelle).
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from . import depot
from .db import connexion, initialiser_schema, reinitialiser
from .droits import droits_de
from .rendu import schema_mermaid, vue_en_markdown

RACINE = Path(__file__).resolve().parent.parent


def _dt(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


def jouer(conn, scenario: dict, encodeur=None, ecrire: bool = True, bavard: bool = True) -> dict:
    """Exécute les étapes. Renvoie les alias résolus et les vues produites."""
    say = print if bavard else (lambda *a, **k: None)
    d = scenario["dossier"]
    depot.creer_dossier(conn, d["id"], d["client_id"], d["titre"], d["description"], d["referent"],
                        d.get("nom_referent"), d.get("domaine"), d.get("consentement_reprise", False), _dt(d["cree_le"]))
    say(f"Dossier {d['id']} créé (référent : {d.get('nom_referent')})")
    ids: dict[str, int] = {}
    res = {"ids": ids, "decisions": {}, "vues": {}}

    for e in scenario["etapes"]:
        a = e["action"]
        if a == "question":
            r = depot.poser_question(conn, d["id"], e["texte"], e["posee_par"], e.get("titre_branche"),
                                     encodeur=encodeur, posee_le=_dt(e["le"]))
            ids[e["alias"]] = r["question_id"]
            res["decisions"][e["alias"]] = r["decision"]
            say(f"\n{e['alias']} (id {r['question_id']}) : {e['texte']}\n   → {r['decision']['mode']} : {r['decision']['explication']}")
        elif a == "valider_rattachement_si_doute":
            if res["decisions"][e["question"]]["mode"] == "a_valider":
                cible = e.get("rattacher_a")
                depot.decider_rattachement(conn, ids[e["question"]], e["par"], ids.get(cible),
                                           e.get("titre_nouvelle_branche"), le=_dt(e["le"]))
                quoi = f"suite de {cible}" if cible else f"nouvelle branche « {e.get('titre_nouvelle_branche')} »"
                say(f"   → le HumAI {e['par']} décide : {quoi}")
        elif a == "piece":
            ids[e["alias"]] = depot.ajouter_piece(
                conn, d["id"], e["nom"], e["stockage_ref"], e["ajoutee_par"], e.get("type_piece"),
                ids.get(e.get("question")), ids.get(e.get("echange")), e.get("visibilite", "dossier"),
                e.get("partagee_avec"), _dt(e["le"]))
        elif a == "echange":
            ids[e["alias"]] = depot.ajouter_echange(
                conn, d["id"], e["humai_id"], _dt(e["debut"]), [ids[q] for q in e["questions"]], _dt(e.get("fin")),
                e.get("rendez_vous_id"), e.get("transcript_ref"))
            say(f"\nÉchange {e['alias']} avec {e['humai_id']} sur {', '.join(e['questions'])}")
        elif a == "cr":
            c = dict(e["cr"])
            c["dossier_id"] = d["id"]
            c["echange_id"] = ids[c.pop("echange")]
            if "remplace" in c:
                c["remplace_cr_id"] = c.pop("remplace")
            c["questions_traitees"] = [{"question_id": ids[q["question"]], "reponse": q["reponse"]}
                                       for q in c["questions_traitees"]]
            for champ in ("valide_le", "publie_le"):
                c[champ] = _dt(c.get(champ))
            depot.ranger_cr(conn, c)
            say(f"CR {c['id']} rangé (v{c.get('version', 1)}, {c['statut']})")
        elif a == "intervenant":
            branches = None
            if e.get("branches_de"):
                donnees = depot.charger(conn, d["id"])
                branches = sorted({donnees.question(ids[q])["branche_id"] for q in e["branches_de"]})
            depot.ajouter_intervenant(conn, d["id"], e["humai_id"], e["role"], e["ajoute_par"], e.get("nom_affiche"),
                                      branches, e.get("voir_transcripts", False), _dt(e.get("debut")))
            say(f"\n{e.get('nom_affiche')} rejoint le dossier ({e['role']})")
        elif a == "vue_reprise":
            vue = depot.vue_reprise(conn, d["id"], e["humai_id"], _dt(e.get("le")))
            res["vues"][e["humai_id"]] = vue
            if ecrire:
                sortie = RACINE / e["sortie"]
                sortie.parent.mkdir(parents=True, exist_ok=True)
                sortie.with_suffix(".json").write_text(json.dumps(vue, ensure_ascii=False, indent=2), encoding="utf-8")
                sortie.with_suffix(".md").write_text(vue_en_markdown(vue), encoding="utf-8")
                say(f"\nVue de reprise de {e['humai_id']} → {e['sortie']}.md / .json")
        elif a == "schema":
            donnees = depot.charger(conn, d["id"])
            res["schema"] = schema_mermaid(donnees, droits_de(donnees, d["referent"]))
            if ecrire:
                (RACINE / e["sortie"]).write_text(res["schema"], encoding="utf-8")
                say(f"Schéma Mermaid du dossier → {e['sortie']}")
        else:
            raise ValueError(f"Action inconnue : {a}")
    return res


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("scenario", type=Path)
    p.add_argument("--reset", action="store_true", help="vider les tables du module avant de jouer le scénario")
    args = p.parse_args()
    with connexion() as conn:
        reinitialiser(conn) if args.reset else initialiser_schema(conn)
        jouer(conn, json.loads(args.scenario.read_text(encoding="utf-8")))
