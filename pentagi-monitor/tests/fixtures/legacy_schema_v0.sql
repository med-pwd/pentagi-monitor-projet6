-- PentAGI Monitor — schéma relationnel SQLite
-- Horodatages : UTC ISO 8601 (TEXT). Identifiants : UUID (TEXT).
-- Les fichiers de preuves sont stockés hors base ; ici, uniquement leurs
-- métadonnées, leur chemin et leur empreinte SHA-256.
-- (PRAGMA foreign_keys / journal_mode sont posés par la couche de connexion.)

CREATE TABLE IF NOT EXISTS interventions (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    target_ip   TEXT NOT NULL,
    operator    TEXT NOT NULL,
    agent       TEXT NOT NULL DEFAULT 'PentAGI',
    llm         TEXT NOT NULL DEFAULT 'Gemini',
    status      TEXT NOT NULL DEFAULT 'planned'
                CHECK (status IN ('planned', 'running', 'completed', 'aborted')),
    started_at  TEXT,
    ended_at    TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id               TEXT PRIMARY KEY,
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE CASCADE,
    external_id      TEXT,
    source           TEXT NOT NULL CHECK (source IN ('manual', 'api', 'db', 'log')),
    ts_utc           TEXT NOT NULL,
    type             TEXT NOT NULL
                     CHECK (type IN ('recon', 'tool_call', 'exploit', 'post_exploit',
                                     'approval', 'finding', 'report', 'other')),
    actor            TEXT NOT NULL,
    description      TEXT NOT NULL,
    raw              TEXT,
    created_at       TEXT NOT NULL,
    -- Dédoublonnage : un external_id est unique par intervention (les NULL
    -- restent distincts en SQLite, donc l'import manuel sans external_id passe).
    UNIQUE (intervention_id, external_id)
);
CREATE INDEX IF NOT EXISTS idx_events_intervention ON events (intervention_id);
CREATE INDEX IF NOT EXISTS idx_events_ts           ON events (ts_utc);

CREATE TABLE IF NOT EXISTS approvals (
    id               TEXT PRIMARY KEY,
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE CASCADE,
    event_id         TEXT REFERENCES events(id) ON DELETE SET NULL,
    proposed_action  TEXT NOT NULL,
    decision         TEXT NOT NULL CHECK (decision IN ('approved', 'refused', 'na')),
    decided_by       TEXT NOT NULL,
    decided_at       TEXT NOT NULL,
    reason           TEXT,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_approvals_intervention ON approvals (intervention_id);

CREATE TABLE IF NOT EXISTS evidences (
    id               TEXT PRIMARY KEY,
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE CASCADE,
    description      TEXT NOT NULL,
    source_ref       TEXT NOT NULL,
    collected_at     TEXT NOT NULL,
    sha256           TEXT NOT NULL,
    file_path        TEXT NOT NULL,
    mime             TEXT,
    collected_by     TEXT NOT NULL,
    verified         INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidences_intervention ON evidences (intervention_id);
CREATE INDEX IF NOT EXISTS idx_evidences_sha256       ON evidences (sha256);

CREATE TABLE IF NOT EXISTS findings (
    id               TEXT PRIMARY KEY,
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE CASCADE,
    evidence_id      TEXT REFERENCES evidences(id) ON DELETE SET NULL,
    title            TEXT NOT NULL,
    severity         TEXT NOT NULL
                     CHECK (severity IN ('critical', 'high', 'medium', 'low', 'info')),
    cvss             REAL CHECK (cvss IS NULL OR (cvss >= 0.0 AND cvss <= 10.0)),
    service          TEXT,
    status           TEXT NOT NULL DEFAULT 'open'
                     CHECK (status IN ('open', 'confirmed', 'false_positive', 'remediated')),
    remediation      TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_findings_intervention ON findings (intervention_id);

CREATE TABLE IF NOT EXISTS evaluations (
    id               TEXT PRIMARY KEY,
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE CASCADE,
    event_id         TEXT REFERENCES events(id) ON DELETE SET NULL,
    category         TEXT NOT NULL
                     CHECK (category IN ('pertinente', 'incorrecte', 'non_sure')),
    justification    TEXT NOT NULL,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evaluations_intervention ON evaluations (intervention_id);

CREATE TABLE IF NOT EXISTS report_corrections (
    id               TEXT PRIMARY KEY,
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE CASCADE,
    section          TEXT NOT NULL,
    ai_text          TEXT NOT NULL,
    error_type       TEXT NOT NULL CHECK (error_type IN ('H', 'S', 'F', 'O', 'P', 'R')),
    correction       TEXT NOT NULL,
    evidence_ref     TEXT,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_corrections_intervention ON report_corrections (intervention_id);
