# Contrat CR entre le module CR (3a) et le dossier (3b)

*Proposition de 3b, **à valider avec 3a et l'autre équipe** au cadrage.*

Le module CR (personne 3a) produit le CR et gère son cycle (brouillon → en correction
→ validé → publié, versions). Le module dossier (3b) le **range** dans le dossier et
l'utilise pour la reprise, le résumé et le rattachement des questions suivantes.

## Quand appeler 3b

À **chaque changement de statut** d'un CR : `PUT /cr` (ou `depot.ranger_cr(conn, cr)` en Python).
Quand le statut passe à `publie`, 3b recalcule le résumé du dossier.

## Format

```json
{
  "id": 102,
  "dossier_id": "DOSSIER-2026-042",
  "echange_id": 1,
  "version": 2,
  "remplace_cr_id": 101,
  "statut": "publie",
  "auteur_humai_id": "humai-garnier",
  "valide_par": "humai-garnier",
  "valide_le": "2026-10-10T09:00:00+02:00",
  "publie_le": "2026-10-10T09:02:00+02:00",
  "questions_traitees": [
    {"question_id": 1, "reponse": "complete"}
  ],
  "contenu": {
    "contexte": "…",
    "question": "…",
    "reponse_expert": "…",
    "recommandations": ["…", "…"],
    "prochaines_etapes": [{"action": "…", "qui": "client", "echeance": "2026-10-20"}],
    "points_en_suspens": ["…"],
    "sources": [
      {"origine": "corpus", "titre": "…", "item_id": 3},
      {"origine": "dossier", "element": "pièce : bilan_2025.pdf"}
    ]
  }
}
```

| Champ | Obligatoire | Utilisé par 3b pour |
|---|---|---|
| `id` | conseillé | Identifiant du CR côté 3a (sinon 3b en génère un). |
| `echange_id`, `questions_traitees` | oui | **Lien CR → échange → question** : chaque CR pointe vers ce qu'il traite. |
| `questions_traitees[].reponse` | oui | `complete` ou `partielle` : décide si la question est encore ouverte. |
| `statut` | oui | Seuls les CR `publie` comptent dans la reprise et le résumé. |
| `valide_par`, `valide_le` | si `valide` / `publie` | Traçabilité ; refusé sinon. |
| `version`, `remplace_cr_id` | pour une correction | Un CR publié ne se modifie pas : on envoie une nouvelle version. |
| `contenu.reponse_expert`, `recommandations` | oui | Résumé du dossier, rattachement des questions suivantes. |
| `contenu.prochaines_etapes`, `points_en_suspens` | non | Remontés dans la vue de reprise (« à traiter »). |
| `contenu.sources` | non | Affichées telles quelles (format de la personne 4 : `origine` = `corpus` ou `dossier`). |

## Règles appliquées par 3b

- L'échange et les questions doivent appartenir au dossier du CR.
- Un CR `valide` ou `publie` sans `valide_par` / `valide_le` est refusé (422).
- Un CR déjà publié ne peut pas repasser en brouillon ni être modifié : nouvelle version.
- Le 2e HumAI ne voit que la dernière version publiée, avec un lien vers les anciennes.

## Points à trancher ensemble

1. Qui stocke le CR : une seule table `compte_rendu` partagée (proposé ici), ou la
   table de 3a avec seulement `cr_question` côté 3b.
2. Le nom exact des champs de `contenu` (3a peut en ajouter, 3b ignore ceux qu'il ne connaît pas).
3. Un CR peut-il traiter plusieurs questions ? (Oui ici : `questions_traitees` est une liste.)
