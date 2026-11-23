# HUMAISEN – Dossier Projet et passage de relais (personne 3b)

Ce module organise le **dossier dans le temps** : il reste lisible quand le client
revient avec d'autres questions, et un **autre HumAI peut le reprendre sans faire
répéter le client**.

## Ce que fait le module

| Socle MVP (répartition 3b) | Où |
|---|---|
| Schéma du dossier (livrable partenaire) | [`docs/schema_dossier.md`](docs/schema_dossier.md) + images [`docs/schemas/*.svg`](docs/schemas/) |
| Structure : questions, branches, échanges, pièces, CR et leurs liens | [`db/schema.sql`](db/schema.sql) |
| Rattacher une nouvelle question, même dans une autre branche | `dossier/rattachement.py`, `depot.poser_question()` |
| En cas de doute, proposer le lien au HumAI | décision `a_valider` + `depot.decider_rattachement()` |
| Vue de reprise du 2e HumAI | `dossier/reprise.py`, `depot.vue_reprise()`, `GET /dossiers/{id}/reprise` |
| Le 2e HumAI ne voit que ce que ses droits autorisent | `dossier/droits.py` |
| Test sur un dossier fictif avec deux échanges | `data/dossier_fictif.json`, `dossier/demo.py`, [`docs/exemples/`](docs/exemples/) |

Bonus « pour aller plus loin » :
- **Questions restées sans réponse** : statut déduit des CR publiés (*ouverte*, *réponse partielle*, *répondue*), plus les *points en suspens* des CR.
- **Vue chronologique** du dossier, filtrée par les droits.
- **Résumé automatique** recalculé à chaque CR publié (historique gardé dans `resume_dossier`).
- En plus : journal des accès à la vue de reprise, schéma Mermaid généré pour un dossier réel.

## Règles appliquées

- **Rattachement** : la nouvelle question est comparée à toutes les questions du dossier,
  chacune représentée par son texte et l'essentiel du CR publié qui y répond. Rattachement
  automatique seulement si une branche se détache nettement ; sinon le lien est **proposé**
  au HumAI, qui peut aussi corriger un rattachement automatique.
- **CR** : seuls les CR **publiés** (donc validés par un HumAI) comptent dans la reprise et
  le résumé ; un CR publié ne se modifie pas (nouvelle version, l'ancienne reste consultable).
- **Droits** : référent (tout), reprise (CR publiés uniquement, transcripts sur option),
  ponctuel (seulement certaines branches). Pas de reprise sans **consentement du client**.
  Pièces *restreintes* visibles seulement par les HumAI avec qui elles sont partagées.
  Les éléments masqués sont comptés, jamais montrés. Chaque consultation est journalisée.
- Uniquement des données fictives.

## Installation

Même base PostgreSQL que `humaisen-kb` (personne 4) ; les tables ne se chevauchent pas.

```bash
cd humaisen-dossier
python -m venv .venv && source .venv/bin/activate      # Windows : .venv\Scripts\activate
pip install -r requirements.txt
docker compose -f ../humaisen-kb/docker-compose.yml up -d
export DOSSIER_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/humaisen
```

Les embeddings viennent de `../humaisen-kb/kb/embeddings.py` (pas de copie du code).

## Utilisation

```bash
python -m dossier.demo data/dossier_fictif.json --reset   # scénario complet → docs/exemples/
python -m eval.evaluer                                    # qualité du rattachement (seuils actuels)
python -m eval.evaluer --grille                           # chercher d'autres seuils
uvicorn dossier.api:app --reload --port 8005              # API, doc sur /docs
python docs/exporter_schemas.py                           # regénérer les SVG (Node.js requis)
```

Tests (ceux qui ont besoin de PostgreSQL sont sautés s'il n'est pas joignable) :

```bash
createdb humaisen_test   # une base dédiée : elle est vidée à chaque test
DOSSIER_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/humaisen_test pytest -q tests
```

## Le scénario de démonstration

`data/dossier_fictif.json` joue le test commun 3a/3b : la gérante d'une brûlerie de café
pose une question de trésorerie → échange 1 → CR publié puis corrigé (version 2) →
nouvelle question sur le délai fournisseur, rattachée automatiquement → échange 2 → CR
publié (+ un brouillon) → question sur un recrutement (l'outil hésite, la HumAI ouvre une
branche « Recrutement ») → la référente part en congé, **Yanis Haddad reprend le dossier**,
une juriste est consultée sur le recrutement seulement → une dernière question que l'outil
propose au HumAI de rattacher.

Résultats : [`docs/exemples/reprise_haddad.md`](docs/exemples/reprise_haddad.md) (reprise
complète) et [`docs/exemples/reprise_lefevre.md`](docs/exemples/reprise_lefevre.md)
(juriste, une seule branche), plus les mêmes vues en JSON.

## API

| Méthode | Route | Rôle |
|---|---|---|
| POST | `/dossiers` | Créer un dossier (et son référent) |
| POST | `/dossiers/{id}/intervenants` | Ajouter un HumAI avec ses droits |
| POST | `/dossiers/{id}/questions` | Nouvelle question → `auto` / `a_valider` / `nouvelle_branche` |
| POST | `/questions/{id}/rattachement` | Décision du HumAI sur le rattachement |
| POST | `/liens/{id}/decision` | Accepter / refuser un lien « voir aussi » |
| POST | `/questions/{id}/cloture` | Clore une question devenue sans objet |
| PATCH | `/branches/{id}` | Renommer une branche |
| POST | `/dossiers/{id}/echanges` | Enregistrer un échange |
| POST | `/dossiers/{id}/pieces` | Enregistrer une pièce |
| PUT | `/cr` | Ranger un CR envoyé par le module CR (3a) |
| GET | `/dossiers/{id}/reprise` | Vue de reprise (`?format=markdown` possible) |
| GET | `/dossiers/{id}/questions-ouvertes` | Questions ouvertes, points en suspens, rattachements à valider |
| GET | `/dossiers/{id}/chronologie` | Vue chronologique |
| GET | `/dossiers/{id}/schema` | Schéma Mermaid du dossier |
| GET | `/dossiers/{id}/cr/{cr}` · `/pieces/{p}` | CR et pièce d'origine (si les droits le permettent) |

Les lectures demandent l'en-tête `X-Humai-Id` (fourni par le backend après authentification).

## Contrats avec les autres (à valider au cadrage)

- **Personne 3a (CR)** : format JSON du CR et appel `PUT /cr` à chaque changement de statut —
  voir [`docs/contrat_cr.md`](docs/contrat_cr.md).
- **Personne 4 (base de connaissances)** : réutilisation de `kb/embeddings.py` ; les `sources`
  du CR gardent son format (`origine` = `corpus` ou `dossier`).
- **Personne 2 (passerelle IA)** : un résumé rédigé par LLM peut remplacer `ResumeurExtractif`
  (même méthode `resumer`) ; les embeddings passeront par la passerelle via `humaisen-kb`.
- **Autre équipe (plateforme)** : les identifiants dossier / client / HumAI / rendez-vous
  sont les leurs ; ils authentifient l'utilisateur et transmettent `X-Humai-Id`. Écrans à
  prévoir : vue de reprise, choix du rattachement quand l'outil hésite, gestion des droits.
  Tout le code de lecture (`droits`, `reprise`, `resume`) ne touche pas la base et peut être
  appelé depuis Django avec un `DonneesDossier` construit à partir de leurs modèles.

## Évaluation du rattachement

24 cas fictifs (`eval/cas_rattachement.json`), modèle local de la personne 4
(`paraphrase-multilingual-MiniLM-L12-v2`) :

| Méthode | Auto faux | Lien manqué | Envoyé au HumAI | Traité seul et juste |
|---|---|---|---|---|
| Texte des questions seul, seuils fixes | 0 | 9 | 46 % | 17 % |
| Texte + CR publié, décision sur la marge (retenue) | **0** | **1** | 58 % | 38 % |

Le modèle plus gros `paraphrase-multilingual-mpnet-base-v2` fait mieux (42 % envoyé au HumAI,
54 % traité seul) mais pèse 1,1 Go : on peut l'activer avec `DOSSIER_MODELE_LOCAL` puis
recalibrer avec `python -m eval.evaluer --grille`.

## Limites connues / pistes

- Le jeu d'évaluation est petit et écrit à la main : les seuils sont indicatifs, à recalibrer
  sur de vrais dossiers (anonymisés).
- Une question de suite peut toucher deux branches : le lien « voir aussi » est proposé au HumAI,
  mais l'outil ne découpe pas une question en deux.
- Le résumé est extractif (aucun texte inventé) ; un LLM le rendrait plus fluide.
- L'en-tête du dossier (titre, besoin initial) est visible par tous les intervenants, même
  ponctuels.
- Pistes : suggestion du HumAI le plus adapté pour la question suivante (à voir avec le
  matching de l'autre équipe), détection des questions posées à l'oral dans le transcript.
