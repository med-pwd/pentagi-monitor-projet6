-- @foreign_keys: off
-- Migration 0003 — M2 : gestion et traçabilité des événements.
--
-- 1. Nouvelle table import_batches : un enregistrement par tentative
--    d'import (fichier, empreinte SHA-256, format, opérateur, compteurs,
--    erreurs, statut). Lignes NON modifiables et NON supprimables (audit).
-- 2. Reconstruction de events (même procédure que 0002 : create _new ->
--    copie colonnes explicites -> drop -> rename), avec :
--      * status        : résultat de l'action (colonne « Résultat » du
--                        journal des actions : succès / échec / partiel /
--                        bloqué), 'unknown' par défaut ;
--      * content_hash  : SHA-256 du contenu normalisé, clé de dédoublonnage
--                        quand external_id est absent ;
--      * import_batch_id, import_row : provenance d'un événement importé
--                        (NULL pour une saisie manuelle).
--    Les lignes existantes sont copiées telles quelles : status = 'unknown',
--    content_hash / import_batch_id / import_row = NULL. Aucune donnée n'est
--    supprimée ni réécrite.

-- import_batches -----------------------------------------------------------------
CREATE TABLE import_batches (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    file_name        TEXT NOT NULL CHECK (length(trim(file_name)) > 0),
    file_sha256      TEXT NOT NULL CHECK (length(file_sha256) = 64),
    file_size        INTEGER NOT NULL CHECK (file_size >= 0),
    format           TEXT NOT NULL CHECK (format IN ('json', 'csv')),
    imported_by      TEXT NOT NULL CHECK (length(trim(imported_by)) > 0),
    status           TEXT NOT NULL
                     CHECK (status IN ('completed', 'completed_with_errors', 'failed')),
    total_rows       INTEGER NOT NULL DEFAULT 0 CHECK (total_rows >= 0),
    inserted_count   INTEGER NOT NULL DEFAULT 0 CHECK (inserted_count >= 0),
    duplicate_count  INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
    error_count      INTEGER NOT NULL DEFAULT 0 CHECK (error_count >= 0),
    errors           TEXT,
    started_at       TEXT NOT NULL,
    finished_at      TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    -- Les compteurs couvrent exactement toutes les lignes lues.
    CHECK (inserted_count + duplicate_count + error_count = total_rows),
    -- Cible de la clé étrangère composite des events (même intervention, H3).
    UNIQUE (id, intervention_id)
);
CREATE INDEX idx_import_batches_intervention ON import_batches (intervention_id);
CREATE INDEX idx_import_batches_sha256       ON import_batches (file_sha256);

CREATE TRIGGER import_batches_no_update
BEFORE UPDATE ON import_batches
BEGIN
    SELECT RAISE(ABORT, 'import_batches : journal d''import non modifiable');
END;

CREATE TRIGGER import_batches_no_delete
BEFORE DELETE ON import_batches
BEGIN
    SELECT RAISE(ABORT, 'import_batches : suppression interdite (journal d''import)');
END;

-- events ---------------------------------------------------------------------------
CREATE TABLE events_new (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    external_id      TEXT CHECK (external_id IS NULL OR length(trim(external_id)) > 0),
    source           TEXT NOT NULL CHECK (source IN ('manual', 'api', 'db', 'log')),
    ts_utc           TEXT NOT NULL,
    type             TEXT NOT NULL
                     CHECK (type IN ('recon', 'tool_call', 'exploit', 'post_exploit',
                                     'approval', 'finding', 'report', 'other')),
    status           TEXT NOT NULL DEFAULT 'unknown'
                     CHECK (status IN ('success', 'failure', 'partial', 'blocked', 'unknown')),
    actor            TEXT NOT NULL,
    description      TEXT NOT NULL,
    raw              TEXT,
    content_hash     TEXT CHECK (content_hash IS NULL OR length(content_hash) = 64),
    import_batch_id  TEXT,
    import_row       INTEGER CHECK (import_row IS NULL OR import_row >= 1),
    created_at       TEXT NOT NULL,
    -- Provenance cohérente : lot et ligne d'origine vont ensemble.
    CHECK ((import_batch_id IS NULL) = (import_row IS NULL)),
    -- Dédoublonnage : un external_id est unique par intervention…
    UNIQUE (intervention_id, external_id),
    -- … et, à défaut, une empreinte de contenu aussi.
    UNIQUE (intervention_id, content_hash),
    -- Un même lot ne peut produire deux événements pour la même ligne.
    UNIQUE (import_batch_id, import_row),
    -- H3 : cible des clés étrangères composites (approvals, evaluations).
    UNIQUE (id, intervention_id),
    -- H3 : le lot d'import appartient à la même intervention.
    FOREIGN KEY (import_batch_id, intervention_id)
        REFERENCES import_batches (id, intervention_id) ON DELETE RESTRICT
);
INSERT INTO events_new
    (id, intervention_id, external_id, source, ts_utc, type, actor,
     description, raw, created_at)
SELECT id, intervention_id, external_id, source, ts_utc, type, actor,
       description, raw, created_at
FROM events;
DROP TABLE events;
ALTER TABLE events_new RENAME TO events;

CREATE INDEX idx_events_intervention ON events (intervention_id);
CREATE INDEX idx_events_ts           ON events (ts_utc);
CREATE INDEX idx_events_batch        ON events (import_batch_id, intervention_id);
