-- HUMAISEN – Base de connaissances (personne 4)
-- Schéma de référence pour une dimension d'embedding de 384
-- (modèle local paraphrase-multilingual-MiniLM-L12-v2).
-- Le schéma réellement appliqué est généré par kb/db.py avec la dimension
-- du fournisseur d'embeddings choisi (384 en local, 1024 pour mistral-embed).

CREATE EXTENSION IF NOT EXISTS vector;

-- Une ressource approuvée du corpus OU un cas anonymisé issu d'un dossier.
CREATE TABLE IF NOT EXISTS knowledge_item (
    id                  SERIAL PRIMARY KEY,
    type                TEXT NOT NULL CHECK (type IN ('ressource', 'cas_anonymise')),
    titre               TEXT NOT NULL,
    domaine             TEXT NOT NULL,
    source              TEXT NOT NULL,          -- affiché au HumAI
    auteur              TEXT,
    date_publication    DATE,
    url                 TEXT,
    -- Rien n'est cherchable tant que ce n'est pas approuvé par un humain.
    statut              TEXT NOT NULL DEFAULT 'propose'
                        CHECK (statut IN ('propose', 'approuve', 'retire')),
    approuve_par        TEXT,
    approuve_le         TIMESTAMPTZ,
    -- Cas anonymisés : empreinte (hash salé) du dossier d'origine, jamais l'id en clair.
    -- Sert uniquement à retirer le cas si le client retire son consentement (RGPD).
    origine_empreinte   TEXT,
    fichier             TEXT UNIQUE,            -- clé de ré-indexation pour les ressources
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Morceaux de texte indexés (sémantique + mots-clés).
CREATE TABLE IF NOT EXISTS knowledge_chunk (
    id          SERIAL PRIMARY KEY,
    item_id     INTEGER NOT NULL REFERENCES knowledge_item(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,
    contenu     TEXT NOT NULL,
    embedding   vector(384) NOT NULL,
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('french', contenu)) STORED
);

-- Modèle d'embeddings qui a construit l'index (fournisseur|modèle|dimension).
-- Recherche et indexation refusent de mélanger deux modèles (voir kb/db.py).
CREATE TABLE IF NOT EXISTS knowledge_meta (
    cle     TEXT PRIMARY KEY,
    valeur  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunk_embedding ON knowledge_chunk
    USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_chunk_tsv ON knowledge_chunk USING gin (tsv);
CREATE INDEX IF NOT EXISTS idx_item_statut_domaine ON knowledge_item (statut, domaine);
