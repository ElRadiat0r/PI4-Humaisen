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

## Contrat avec les autres (à valider au cadrage)

**Personne 3 (CR)** appelle `POST /contexte` (ou `contexte_pour_cr()`) avec le dossier :

```json
{ "id": "D-1", "description": "...", "domaine": "finance_pme",
  "pieces": [{"nom": "bilan.pdf", "texte": "..."}], "transcript": "..." }
```

et reçoit deux listes séparées :

```json
{
  "dossier": [{"origine": "dossier", "extrait": "...", "source": {"dossier_id": "D-1", "element": "pièce : bilan.pdf"}}],
  "corpus":  [{"origine": "corpus", "type": "ressource", "extrait": "...", "score": 0.032, "similarite": 0.71,
               "source": {"item_id": 3, "chunk_id": 8, "titre": "...", "source": "...", "auteur": "...",
                          "date": "2026-10-05", "url": null, "domaine": "finance_pme"}}]
}
```

**Personne 2 (passerelle IA)** : démarrer `../humaisen-ia`, puis définir
`KB_EMBEDDING_PROVIDER=passerelle`, `KB_PASSERELLE_URL=http://127.0.0.1:8002` et le
même `IA_SERVICE_TOKEN` côté backend. Le client interroge la dimension du modèle et passe
par la passerelle pour l'indexation et la recherche. Recréer l’index de démonstration
après un changement de modèle, même à dimension identique.

**Personne 1 (audio)** : les transcripts peuvent être anonymisés avec `POST /anonymiser`.

**Autre équipe (plateforme)** : entité *Knowledge item* = table `knowledge_item`. Elle a
besoin d'un écran admin pour relire et approuver les cas `propose`, et d'un affichage des
sources pour le HumAI. Choix Supabase / Django à trancher : les deux fonctionnent
(Supabase est un PostgreSQL avec pgvector).

## Embeddings

- `local` (par défaut) : `paraphrase-multilingual-MiniLM-L12-v2`, gratuit, rien ne sort de la machine.
- `mistral` : `mistral-embed` via l'API (clé `MISTRAL_API_KEY`).
- `hashing` : sans modèle, uniquement pour tester hors ligne (ne comprend pas le sens).

Changer de fournisseur change la dimension des vecteurs : relancer l'indexation avec `--reset`.

## Limites connues / pistes

- L'anonymisation masque parfois trop (ex. « tél. » ou un nom commun pris pour un lieu) :
  c'est voulu (mieux vaut trop que pas assez), et la relecture humaine corrige.
- Le corpus de démo est très petit : les scores d'évaluation sont donc faciles à atteindre.
  Ajouter des ressources et des requêtes de test plus difficiles (reformulations, hors sujet).
- Pistes « pour aller plus loin » : besoins récurrents entre dossiers, reclassement
  (reranker), vérification automatique que les suggestions citent une source.
