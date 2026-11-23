"""Évalue le rattachement des questions et aide à choisir les seuils.

    python -m eval.evaluer                    # seuils actuels (config)
    python -m eval.evaluer --grille           # essaie plusieurs couples de seuils
    python -m eval.evaluer --fournisseur hashing

Ce qui compte, par ordre de gravité :
- rattachement auto FAUX : la question part dans la mauvaise branche sans que personne ne vérifie ;
- lien manqué : nouvelle branche alors qu'il y avait un lien (le HumAI peut corriger, mais doit le voir) ;
- doute : le HumAI doit trancher (sûr, mais lui prend du temps).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from dossier import config
from dossier.rattachement import decider, scorer
from dossier.similarite import get_encodeur

CAS = Path(__file__).with_name("cas_rattachement.json")


def preparer(encodeur, a_q_seule: bool = False) -> list[dict]:
    """Calcule une fois les scores de chaque nouvelle question (indépendant des seuils)."""
    donnees = json.loads(CAS.read_text(encoding="utf-8"))
    cas = []
    for d in donnees["dossiers"]:
        branches = {b: i for i, b in enumerate(dict.fromkeys(q["branche"] for q in d["existantes"]))}
        ids = {q["id"]: n for n, q in enumerate(d["existantes"])}
        # Comme dans le dossier : la question + l'extrait du CR publié qui y répond.
        existantes = [{"id": n, "branche_id": branches[q["branche"]], "texte": q["texte"],
                       "texte_rattachement": q["texte"] if a_q_seule else f"{q['texte']} {q.get('cr_publie', '')}"}
                      for n, q in enumerate(d["existantes"])]
        branche_de = {n: q["branche_id"] for n, q in enumerate(existantes)}
        for nq in d["nouvelles"]:
            attendus = [nq["attendu"], *nq.get("acceptables", [])]
            cas.append({
                "texte": nq["texte"],
                "candidats": scorer(nq["texte"], [dict(q) for q in existantes], encodeur),
                # Branche(s) correcte(s) ; None = nouvelle branche.
                "branches_ok": {None if a is None else branche_de[ids[a]] for a in attendus},
                "attendu_lien": nq["attendu"] is not None,
            })
    return cas


def evaluer(cas: list[dict], seuil_nouvelle: float, marge_auto: float, detail: bool = False) -> dict:
    r = {"auto_juste": 0, "auto_faux": 0, "doute_bonne_proposition": 0, "doute_mauvaise_proposition": 0,
         "nouvelle_juste": 0, "lien_manque": 0}
    for c in cas:
        dec = decider(c["candidats"], seuil_nouvelle, marge_auto)
        propose = next((l for l in dec.liens if l.type == "suite"), None)
        branche_proposee = next((x.branche_id for x in c["candidats"] if propose and x.question_id == propose.question_liee_id), None)
        if dec.mode == "auto":
            cle = "auto_juste" if dec.branche_id in c["branches_ok"] else "auto_faux"
        elif dec.mode == "a_valider":
            cle = "doute_bonne_proposition" if branche_proposee in c["branches_ok"] or None in c["branches_ok"] \
                else "doute_mauvaise_proposition"
        else:
            cle = "nouvelle_juste" if None in c["branches_ok"] else "lien_manque"
        r[cle] += 1
        if detail:
            top = c["candidats"][0].score if c["candidats"] else 0
            marge = f"{dec.marge:.2f}" if dec.marge is not None else "  - "
            print(f"  {dec.mode:16s} score {top:.2f} marge {marge}  {cle:27s} {c['texte']}")
    n = len(cas)
    r["n"] = n
    r["sans_humai_juste_%"] = round(100 * (r["auto_juste"] + r["nouvelle_juste"]) / n)
    r["doute_%"] = round(100 * (r["doute_bonne_proposition"] + r["doute_mauvaise_proposition"]) / n)
    # Coût : une erreur silencieuse coûte bien plus qu'une question au HumAI.
    r["cout"] = 5 * r["auto_faux"] + 3 * r["lien_manque"] + 1 * (r["doute_bonne_proposition"] + r["doute_mauvaise_proposition"])
    return r


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--fournisseur", default=None, help="local | mistral | hashing")
    p.add_argument("--grille", action="store_true", help="essayer plusieurs couples de seuils")
    p.add_argument("--question-seule", action="store_true",
                   help="représenter les questions précédentes sans le contenu de leur CR (pour comparer)")
    a = p.parse_args()
    cas = preparer(get_encodeur(a.fournisseur), a.question_seule)

    if a.grille:
        lignes = []
        for s_n in [x / 100 for x in range(20, 56, 5)]:
            for m in [x / 100 for x in range(5, 41, 5)]:
                lignes.append((s_n, m, evaluer(cas, s_n, m)))
        lignes.sort(key=lambda l: (l[2]["cout"], -l[2]["sans_humai_juste_%"]))
        print("seuil_nouvelle  marge_auto  auto_faux  lien_manqué  doute%  sans_humai_juste%  coût")
        for s_n, m, r in lignes[:12]:
            print(f"     {s_n:.2f}         {m:.2f}      {r['auto_faux']:>5}      {r['lien_manque']:>5}      "
                  f"{r['doute_%']:>4}        {r['sans_humai_juste_%']:>4}          {r['cout']}")
        return

    print(f"Modèle : {config.MODELE_LOCAL if (a.fournisseur or config.EMBEDDING_PROVIDER) == 'local' else a.fournisseur}")
    print(f"Seuils : nouvelle branche si score < {config.SEUIL_NOUVELLE}, auto si marge >= {config.MARGE_AUTO}")
    print(json.dumps(evaluer(cas, config.SEUIL_NOUVELLE, config.MARGE_AUTO, detail=True), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
