-- HUMAISEN – Dossier Projet et passage de relais (personne 3b)
--
-- Un dossier grandit dans le temps :
--   question → échange avec un HumAI → compte rendu (CR) → nouvelle question → ...
-- Les questions sont rangées en branches (un sujet = une branche) et peuvent être
-- liées entre elles, y compris d'une branche à l'autre. Un 2e HumAI peut reprendre
-- le dossier : il ne voit que ce que ses droits autorisent.
--
-- Script idempotent (CREATE ... IF NOT EXISTS) : appliqué par dossier/db.py.
-- Les identifiants de dossier, client, HumAI et rendez-vous viennent du backend
-- de l'autre équipe (texte libre ici, clés étrangères à poser lors de l'intégration).

CREATE TABLE IF NOT EXISTS dossier (
    id                      TEXT PRIMARY KEY,                   -- ex. DOSSIER-2026-010
    client_id               TEXT NOT NULL,
    titre                   TEXT NOT NULL,
    description             TEXT NOT NULL,                      -- besoin exprimé à l'ouverture
    domaine                 TEXT,
    statut                  TEXT NOT NULL DEFAULT 'ouvert'
                            CHECK (statut IN ('ouvert', 'en_pause', 'clos')),
    -- Le client accepte qu'un autre HumAI que le référent accède au dossier.
    -- Sans ce consentement, aucune reprise n'est possible.
    consentement_reprise    BOOLEAN NOT NULL DEFAULT false,
    cree_le                 TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Les HumAI qui interviennent sur le dossier et ce qu'ils ont le droit de voir.
--   referent : le HumAI principal, voit tout (y compris les brouillons de CR) ;
--   reprise  : un 2e HumAI qui reprend le dossier, ne voit que les CR publiés ;
--   ponctuel : un HumAI consulté sur une partie du dossier (branches listées).
CREATE TABLE IF NOT EXISTS intervenant (
    id                  SERIAL PRIMARY KEY,
    dossier_id          TEXT NOT NULL REFERENCES dossier(id) ON DELETE CASCADE,
    humai_id            TEXT NOT NULL,
    nom_affiche         TEXT,
    role                TEXT NOT NULL CHECK (role IN ('referent', 'reprise', 'ponctuel')),
    branches            INTEGER[],              -- NULL = tout le dossier
    voir_transcripts    BOOLEAN NOT NULL DEFAULT false,
    debut               TIMESTAMPTZ NOT NULL DEFAULT now(),
    fin                 TIMESTAMPTZ,            -- après cette date, plus d'accès
    ajoute_par          TEXT NOT NULL,
    UNIQUE (dossier_id, humai_id),
    CHECK (role <> 'ponctuel' OR branches IS NOT NULL)
);

-- Une branche = une suite de questions sur un même sujet (ex. « Trésorerie »).
CREATE TABLE IF NOT EXISTS branche (
    id          SERIAL PRIMARY KEY,
    dossier_id  TEXT NOT NULL REFERENCES dossier(id) ON DELETE CASCADE,
    titre       TEXT NOT NULL,
    creee_le    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS question (
    id                  SERIAL PRIMARY KEY,
    dossier_id          TEXT NOT NULL REFERENCES dossier(id) ON DELETE CASCADE,
    -- NULL tant que l'outil hésite et que le HumAI n'a pas choisi le rattachement.
    branche_id          INTEGER REFERENCES branche(id),
    texte               TEXT NOT NULL,
    posee_par           TEXT NOT NULL,          -- client_id ou humai_id
    posee_le            TIMESTAMPTZ NOT NULL DEFAULT now(),
    etat_rattachement   TEXT NOT NULL DEFAULT 'rattachee'
                        CHECK (etat_rattachement IN ('rattachee', 'a_rattacher')),
    -- Clôture manuelle (question devenue sans objet). « Répondue » se déduit des CR publiés.
    close_par           TEXT,
    close_le            TIMESTAMPTZ,
    motif_cloture       TEXT,
    embedding           REAL[],                 -- cache pour le rattachement
    CHECK ((branche_id IS NULL) = (etat_rattachement = 'a_rattacher'))
);

-- Lien d'une question vers une question précédente.
--   suite      : la question prolonge la précédente (elle rejoint sa branche) ;
--   voir_aussi : lien vers une question d'une autre branche.
-- Un lien 'propose' attend la décision du HumAI (cas de doute).
CREATE TABLE IF NOT EXISTS lien_question (
    id                  SERIAL PRIMARY KEY,
    question_id         INTEGER NOT NULL REFERENCES question(id) ON DELETE CASCADE,
    question_liee_id    INTEGER NOT NULL REFERENCES question(id) ON DELETE CASCADE,
    type                TEXT NOT NULL CHECK (type IN ('suite', 'voir_aussi')),
    score               REAL,                   -- similarité calculée (NULL si lien posé à la main)
    statut              TEXT NOT NULL CHECK (statut IN ('propose', 'accepte', 'refuse')),
    origine             TEXT NOT NULL CHECK (origine IN ('auto', 'humai')),
    decide_par          TEXT,
    decide_le           TIMESTAMPTZ,
    cree_le             TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (question_id, question_liee_id),
    CHECK (question_id <> question_liee_id)
);
-- Une question a au plus une « suite » acceptée (sa question parente).
CREATE UNIQUE INDEX IF NOT EXISTS uniq_suite_acceptee
    ON lien_question (question_id) WHERE type = 'suite' AND statut = 'accepte';

-- Un échange = une consultation entre le client et un HumAI.
CREATE TABLE IF NOT EXISTS echange (
    id              SERIAL PRIMARY KEY,
    dossier_id      TEXT NOT NULL REFERENCES dossier(id) ON DELETE CASCADE,
    humai_id        TEXT NOT NULL,
    rendez_vous_id  TEXT,                   -- côté agenda (autre équipe)
    debut           TIMESTAMPTZ NOT NULL,
    fin             TIMESTAMPTZ,
    transcript_ref  TEXT,                   -- référence vers le transcript (personne 1), pas le texte
    statut          TEXT NOT NULL DEFAULT 'termine'
                    CHECK (statut IN ('prevu', 'en_cours', 'termine', 'annule'))
);

-- Questions abordées pendant un échange.
CREATE TABLE IF NOT EXISTS echange_question (
    echange_id  INTEGER NOT NULL REFERENCES echange(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES question(id) ON DELETE CASCADE,
    PRIMARY KEY (echange_id, question_id)
);

-- Pièces jointes (le fichier est stocké par le backend, on garde la référence).
--   dossier    : visible par les HumAI du dossier (selon leur périmètre) ;
--   restreinte : visible seulement par qui l'a ajoutée et les HumAI listés.
CREATE TABLE IF NOT EXISTS piece (
    id              SERIAL PRIMARY KEY,
    dossier_id      TEXT NOT NULL REFERENCES dossier(id) ON DELETE CASCADE,
    nom             TEXT NOT NULL,
    type_piece      TEXT,                   -- bilan, devis, contrat...
    stockage_ref    TEXT NOT NULL,
    ajoutee_par     TEXT NOT NULL,
    ajoutee_le      TIMESTAMPTZ NOT NULL DEFAULT now(),
    question_id     INTEGER REFERENCES question(id) ON DELETE SET NULL,
    echange_id      INTEGER REFERENCES echange(id) ON DELETE SET NULL,
    visibilite      TEXT NOT NULL DEFAULT 'dossier' CHECK (visibilite IN ('dossier', 'restreinte')),
    partagee_avec   TEXT[] NOT NULL DEFAULT '{}'
);

-- Comptes rendus : produits par le module CR (personne 3a), rangés ici.
-- L'id est celui du module CR. Une correction après publication = un nouveau CR
-- (version + 1) qui pointe vers l'ancien avec remplace_cr_id : rien n'est effacé.
CREATE TABLE IF NOT EXISTS compte_rendu (
    id                  INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    dossier_id          TEXT NOT NULL REFERENCES dossier(id) ON DELETE CASCADE,
    echange_id          INTEGER NOT NULL REFERENCES echange(id),
    version             INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    remplace_cr_id      INTEGER REFERENCES compte_rendu(id),
    statut              TEXT NOT NULL
                        CHECK (statut IN ('brouillon', 'en_correction', 'valide', 'publie')),
    contenu             JSONB NOT NULL,         -- format JSON du CR (contrat avec 3a)
    auteur_humai_id     TEXT NOT NULL,
    valide_par          TEXT,
    valide_le           TIMESTAMPTZ,
    publie_le           TIMESTAMPTZ,
    cree_le             TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (statut NOT IN ('valide', 'publie') OR (valide_par IS NOT NULL AND valide_le IS NOT NULL)),
    CHECK (statut <> 'publie' OR publie_le IS NOT NULL)
);

-- Chaque CR pointe vers la ou les questions qu'il traite.
CREATE TABLE IF NOT EXISTS cr_question (
    cr_id       INTEGER NOT NULL REFERENCES compte_rendu(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES question(id) ON DELETE CASCADE,
    reponse     TEXT NOT NULL CHECK (reponse IN ('complete', 'partielle')),
    PRIMARY KEY (cr_id, question_id)
);

-- Résumé du dossier, recalculé à chaque publication de CR (historique conservé).
-- Une partie par branche, pour pouvoir n'en montrer qu'une partie selon les droits.
CREATE TABLE IF NOT EXISTS resume_dossier (
    id          SERIAL PRIMARY KEY,
    dossier_id  TEXT NOT NULL REFERENCES dossier(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    parties     JSONB NOT NULL,                 -- [{"branche_id", "texte", "cr_ids"}]
    methode     TEXT NOT NULL,                  -- 'extractif' ou nom du modèle LLM
    genere_le   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dossier_id, version)
);

-- Qui a consulté la vue de reprise et quand (traçabilité RGPD).
CREATE TABLE IF NOT EXISTS journal_acces (
    id          SERIAL PRIMARY KEY,
    dossier_id  TEXT NOT NULL REFERENCES dossier(id) ON DELETE CASCADE,
    humai_id    TEXT NOT NULL,
    vue         TEXT NOT NULL,
    consulte_le TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_question_dossier ON question (dossier_id, branche_id);
CREATE INDEX IF NOT EXISTS idx_cr_dossier ON compte_rendu (dossier_id, statut);
CREATE INDEX IF NOT EXISTS idx_piece_dossier ON piece (dossier_id);
