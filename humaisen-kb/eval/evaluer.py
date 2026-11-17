"""Mesure de la pertinence de la recherche et de la qualité de l'anonymisation.

Usage :
    python -m eval.evaluer recherche        # compare les 3 modes de recherche
    python -m eval.evaluer anonymisation    # taux de données personnelles bien masquées
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent


def evaluer_recherche(k: int = 3) -> dict:
    from kb.db import connexion
    from kb.search import search

    cas = json.loads((ICI / "cas_test_recherche.json").read_text(encoding="utf-8"))
    conn = connexion()
    fichier_par_item = dict(conn.execute("SELECT id, fichier FROM knowledge_item").fetchall())
    resultats = {}
    for mode in ("semantique", "mots_cles", "hybride"):
        hits, rr, rappel = 0, 0.0, 0.0
        for c in cas:
            res = search(c["requete"], k=k, mode=mode, conn=conn)
            trouves = [fichier_par_item.get(r["source"]["item_id"]) for r in res]
            attendus = set(c["attendus"])
            if attendus & set(trouves):
                hits += 1
            rang = next((i + 1 for i, f in enumerate(trouves) if f in attendus), None)
            rr += 1 / rang if rang else 0
            rappel += len(attendus & set(trouves)) / len(attendus)
        n = len(cas)
        resultats[mode] = {f"hit@{k}": round(hits / n, 3), "MRR": round(rr / n, 3), f"rappel@{k}": round(rappel / n, 3)}
    conn.close()
    print(f"{len(cas)} requêtes de test, k={k}")
    print(f"{'mode':<12} {'hit@'+str(k):>8} {'MRR':>8} {'rappel@'+str(k):>10}")
    for m, r in resultats.items():
        print(f"{m:<12} {r[f'hit@{k}']:>8} {r['MRR']:>8} {r[f'rappel@{k}']:>10}")
    return resultats


def evaluer_anonymisation() -> dict:
    from kb.anonymizer import anonymiser

    cas = json.loads((ICI / "cas_test_anonymisation.json").read_text(encoding="utf-8"))
    total, masques, fuites = 0, 0, []
    for c in cas:
        sortie = anonymiser(c["texte"], noms_connus=c["noms_connus"]).texte
        for valeur in c["a_masquer"]:
            total += 1
            if valeur in sortie:
                fuites.append(valeur)
            else:
                masques += 1
    taux = masques / total
    print(f"Données personnelles masquées : {masques}/{total} ({taux:.0%})")
    for f in fuites:
        print(f"  FUITE : {f!r}")
    return {"rappel_anonymisation": round(taux, 3), "fuites": fuites}


if __name__ == "__main__":
    quoi = sys.argv[1] if len(sys.argv) > 1 else "recherche"
    evaluer_recherche() if quoi == "recherche" else evaluer_anonymisation()
