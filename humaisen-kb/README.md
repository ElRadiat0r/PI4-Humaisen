# HUMAISEN – Base de connaissances et anonymisation (personne 4)

Ce module couvre la partie « Base de connaissances » du cahier des charges P127 :
**cas anonymisés (avec consentement)** et **recherche avec affichage de la source**,
ainsi que l'exigence RGPD **« anonymisation avant toute réutilisation »**.

## Ce que fait le module

| Socle MVP (répartition) | Où |
|---|---|
| Petit corpus de ressources approuvées | `corpus/ressources/*.md` (6 fiches fictives, 3 domaines) |
| Indexation dans pgvector | `kb/indexer.py`, `db/schema.sql` |
| Recherche avec la source affichée | `kb/search.py` → `search()` |
| Séparer dossier client et corpus | `kb/search.py` → `contexte_pour_cr()` (champ `origine`) |
| Anonymisation avec consentement | `kb/anonymizer.py` (Presidio + spaCy français), `kb/cas.py` |
| Cas de test et mesure de la pertinence | `eval/` |

Bonus déjà présent : **recherche hybride** (sens + mots-clés, fusion RRF).

## Règles appliquées

- Seuls les éléments au statut `approuve` sont cherchables. Un cas anonymisé entre
  au statut `propose` : un humain relit l'anonymisation avant de l'approuver.
- Pas de consentement de réutilisation → le cas est refusé (`ConsentementManquant`, HTTP 403).
- L'id du dossier d'origine n'est jamais stocké en clair (hash salé) ; il sert seulement à
  supprimer le cas si le client retire son consentement (`DELETE /cas/{dossier_id}`).
- Les noms connus du dossier (client, HumAI, entreprise) sont toujours masqués, même si
  le modèle de reconnaissance les rate.
- Uniquement des données fictives.

## Installation

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m spacy download fr_core_news_md
docker compose up -d          # PostgreSQL + pgvector
cp .env.example .env && export $(cat .env | xargs)
```

## Utilisation

```bash
python -m kb.indexer corpus/ressources --reset         # indexer le corpus
python -m kb.cas proposer data/dossiers_fictifs.json   # anonymiser et proposer des cas
python -m kb.cas approuver 7 --par "admin"             # valider un cas après relecture
python -m eval.evaluer recherche                       # hit@3, MRR, rappel@3 par mode
python -m eval.evaluer anonymisation                   # % de données personnelles masquées
pytest -q tests
uvicorn kb.api:app --reload --port 8004                # API, doc sur /docs
```

## Contrat avec les autres

**Brouillon de CR (passerelle, personne 2 ; module CR, personne 3a)** : le plus simple est
`POST /demande-cr` (ou `demande_cr()` en Python). Il renvoie le corps **exact** attendu par
`POST /v1/brouillons` de la passerelle (`DemandeCR`) :

```json
{
  "dossier": {"id": "DOSSIER-2026-042", "description": "...", "domaine": "finance_pme",
              "pieces": [{"nom": "bilan.pdf", "texte": "..."}]},
  "consultation_id": "CONSULT-1",
  "question": "Comment éviter le découvert ?",
  "transcript": "..."
}
```

→

```json
{
  "dossier_id": "DOSSIER-2026-042", "consultation_id": "CONSULT-1", "question": "...", "transcript": "...",
  "dossier": [{"origine": "dossier", "extrait": "...", "source": {"dossier_id": "DOSSIER-2026-042", "element": "pièce : bilan.pdf"}}],
  "corpus":  [{"origine": "corpus", "type": "ressource", "extrait": "...", "score": 0.032, "similarite": 0.71,
               "source": {"item_id": 3, "chunk_id": 8, "titre": "...", "source": "...", "auteur": "...",
                          "date": "2026-10-05", "url": null, "domaine": "finance_pme"}}]
}
```

`POST /contexte` (`contexte_pour_cr()`) renvoie seulement les deux listes `dossier` et `corpus`.
Garanties, vérifiées par `tests/test_integration.py` contre le schéma de la passerelle :
- au plus 16 extraits du dossier et 12 du corpus, 16 000 caractères par extrait ;
- le transcript oriente la recherche mais n'est pas recopié dans `dossier` (la passerelle le
  reçoit dans son champ `transcript`, cité `T1`) ;
- `domaine` absent ou `indetermine` (qualification incertaine) → recherche dans tout le corpus ;
- les pièces doivent arriver **déjà filtrées selon les droits** (module dossier, 3b) et avec
  leur **texte extrait** (le module dossier ne stocke qu'une référence de fichier).

**Personne 2 (passerelle IA)** : démarrer `../humaisen-ia`, puis définir
`KB_EMBEDDING_PROVIDER=passerelle`, `KB_PASSERELLE_URL=http://127.0.0.1:8002` et le
même `IA_SERVICE_TOKEN` côté backend. Le client interroge la dimension du modèle et passe
par la passerelle pour l'indexation et la recherche.

**Personne 3b (dossier)** : son module importe `kb/embeddings.py` (`get_provider`,
`LocalSentenceTransformer`) pour le rattachement des questions : ne pas changer ces noms.
Mêmes base PostgreSQL, tables distinctes (`knowledge_*` ici).

**Personne 1 (audio)** : les transcripts peuvent être anonymisés avec `POST /anonymiser`.

**Autre équipe (plateforme)** : entité *Knowledge item* = table `knowledge_item`. Elle a
besoin d'un écran admin pour relire et approuver les cas `propose`, et d'un affichage des
sources pour le HumAI. Choix Supabase / Django à trancher : les deux fonctionnent
(Supabase est un PostgreSQL avec pgvector).

**À trancher ensemble** :
- *Consentement de réutilisation* : le dossier (3b) n'a que `consentement_reprise`. Un cas
  anonymisé a besoin d'un `consentement_reutilisation` distinct (cahier des charges :
  « Consentements : enregistrement, réutilisation »). Proposition : colonne dans la table `dossier`.
- *Format des sources dans le CR* : la passerelle renvoie `references` (`{"C1": {"origine":
  "corpus", "source": {...}}}`), le contrat CR de 3b prévoit une liste à plat
  (`{"origine": "corpus", "titre": "...", "item_id": 3}`). Garder une seule forme.

## Embeddings

- `local` (par défaut) : `paraphrase-multilingual-MiniLM-L12-v2`, gratuit, rien ne sort de la machine.
- `passerelle` : le service IA commun (personne 2) ; en démo il utilise « hachage-v1 ».
- `mistral` : `mistral-embed` via l'API (clé `MISTRAL_API_KEY`).
- `hashing` : sans modèle, uniquement pour tester hors ligne (ne comprend pas le sens).

L'index retient le modèle qui l'a construit (`knowledge_meta`, ex. `passerelle|demo|hachage-v1|384`).
Si le modèle configuré est différent, **même à dimension identique**, recherche et indexation
s'arrêtent avec un message clair (`IndexIncompatible`, HTTP 409) : relancer l'indexation avec `--reset`.

Les domaines du corpus doivent être ceux de la qualification de la passerelle :
`finance_pme`, `creation_entreprise`, `rh_management` (vérifié à l'indexation).

## Limites connues / pistes

- L'anonymisation masque parfois trop (ex. « tél. » ou un nom commun pris pour un lieu) :
  c'est voulu (mieux vaut trop que pas assez), et la relecture humaine corrige.
- Le corpus de démo est très petit : les scores d'évaluation sont donc faciles à atteindre.
  Ajouter des ressources et des requêtes de test plus difficiles (reformulations, hors sujet).
- Pistes « pour aller plus loin » : besoins récurrents entre dossiers, reclassement
  (reranker), vérification automatique que les suggestions citent une source.
