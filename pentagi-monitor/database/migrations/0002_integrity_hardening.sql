-- @foreign_keys: off
-- Migration 0002 — durcissement de l'intégrité (audit H1, H2, H3).
--
-- H1 : chaque clé primaire « id » devient NOT NULL et non vide.
-- H2 : plus aucune suppression en cascade (ON DELETE RESTRICT partout) ;
--      les preuves ne peuvent plus être supprimées et leurs champs de
--      provenance / empreinte deviennent immuables (triggers).
-- H3 : une ligne ne peut référencer un event ou une preuve que de SA PROPRE
--      intervention (clés étrangères composites sur (id, intervention_id)).
--
-- Procédure de reconstruction SQLite (une table à la fois) :
--   CREATE <t>_new -> INSERT ... SELECT (colonnes explicites) -> DROP <t>
--   -> ALTER TABLE <t>_new RENAME TO <t>.
-- Ne JAMAIS renommer l'ancienne table : SQLite réécrirait les FK des enfants.
-- Les clés étrangères sont désactivées pendant la migration (directive
-- ci-dessus) ; le moteur exécute PRAGMA foreign_key_check avant le COMMIT.
-- Aucune ligne n'est supprimée ni modifiée : les données sont copiées telles
-- quelles. Les données incompatibles sont détectées AVANT par le fichier
-- 0002_integrity_hardening.precheck.sql et la migration est alors refusée.

-- interventions -------------------------------------------------------------
CREATE TABLE interventions_new (
    id          TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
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
INSERT INTO interventions_new
    (id, title, target_ip, operator, agent, llm, status,
     started_at, ended_at, created_at, updated_at)
SELECT id, title, target_ip, operator, agent, llm, status,
       started_at, ended_at, created_at, updated_at
FROM interventions;
DROP TABLE interventions;
ALTER TABLE interventions_new RENAME TO interventions;

-- events ----------------------------------------------------------------------
CREATE TABLE events_new (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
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
    -- Dédoublonnage : un external_id est unique par intervention.
    UNIQUE (intervention_id, external_id),
    -- H3 : cible des clés étrangères composites (approvals, evaluations).
    UNIQUE (id, intervention_id)
);
INSERT INTO events_new
    (id, intervention_id, external_id, source, ts_utc, type, actor,
     description, raw, created_at)
SELECT id, intervention_id, external_id, source, ts_utc, type, actor,
       description, raw, created_at
FROM events;
DROP TABLE events;
ALTER TABLE events_new RENAME TO events;

-- approvals -------------------------------------------------------------------
CREATE TABLE approvals_new (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    event_id         TEXT,
    proposed_action  TEXT NOT NULL,
    decision         TEXT NOT NULL CHECK (decision IN ('approved', 'refused', 'na')),
    decided_by       TEXT NOT NULL,
    decided_at       TEXT NOT NULL,
    reason           TEXT,
    created_at       TEXT NOT NULL,
    -- H3 : l'event référencé appartient à la même intervention.
    FOREIGN KEY (event_id, intervention_id)
        REFERENCES events (id, intervention_id) ON DELETE RESTRICT
);
INSERT INTO approvals_new
    (id, intervention_id, event_id, proposed_action, decision, decided_by,
     decided_at, reason, created_at)
SELECT id, intervention_id, event_id, proposed_action, decision, decided_by,
       decided_at, reason, created_at
FROM approvals;
DROP TABLE approvals;
ALTER TABLE approvals_new RENAME TO approvals;

-- evidences -------------------------------------------------------------------
CREATE TABLE evidences_new (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    description      TEXT NOT NULL,
    source_ref       TEXT NOT NULL,
    collected_at     TEXT NOT NULL,
    sha256           TEXT NOT NULL,
    file_path        TEXT NOT NULL,
    mime             TEXT,
    collected_by     TEXT NOT NULL,
    verified         INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),
    created_at       TEXT NOT NULL,
    -- H3 : cible de la clé étrangère composite (findings).
    UNIQUE (id, intervention_id)
);
INSERT INTO evidences_new
    (id, intervention_id, description, source_ref, collected_at, sha256,
     file_path, mime, collected_by, verified, created_at)
SELECT id, intervention_id, description, source_ref, collected_at, sha256,
       file_path, mime, collected_by, verified, created_at
FROM evidences;
DROP TABLE evidences;
ALTER TABLE evidences_new RENAME TO evidences;

-- findings --------------------------------------------------------------------
CREATE TABLE findings_new (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    evidence_id      TEXT,
    title            TEXT NOT NULL,
    severity         TEXT NOT NULL
                     CHECK (severity IN ('critical', 'high', 'medium', 'low', 'info')),
    cvss             REAL CHECK (cvss IS NULL OR (cvss >= 0.0 AND cvss <= 10.0)),
    service          TEXT,
    status           TEXT NOT NULL DEFAULT 'open'
                     CHECK (status IN ('open', 'confirmed', 'false_positive', 'remediated')),
    remediation      TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    -- H3 : la preuve référencée appartient à la même intervention.
    FOREIGN KEY (evidence_id, intervention_id)
        REFERENCES evidences (id, intervention_id) ON DELETE RESTRICT
);
INSERT INTO findings_new
    (id, intervention_id, evidence_id, title, severity, cvss, service, status,
     remediation, created_at, updated_at)
SELECT id, intervention_id, evidence_id, title, severity, cvss, service, status,
       remediation, created_at, updated_at
FROM findings;
DROP TABLE findings;
ALTER TABLE findings_new RENAME TO findings;

-- evaluations -----------------------------------------------------------------
CREATE TABLE evaluations_new (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    event_id         TEXT,
    category         TEXT NOT NULL
                     CHECK (category IN ('pertinente', 'incorrecte', 'non_sure')),
    justification    TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    -- H3 : l'event évalué appartient à la même intervention.
    FOREIGN KEY (event_id, intervention_id)
        REFERENCES events (id, intervention_id) ON DELETE RESTRICT
);
INSERT INTO evaluations_new
    (id, intervention_id, event_id, category, justification, created_at)
SELECT id, intervention_id, event_id, category, justification, created_at
FROM evaluations;
DROP TABLE evaluations;
ALTER TABLE evaluations_new RENAME TO evaluations;

-- report_corrections ----------------------------------------------------------
CREATE TABLE report_corrections_new (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    section          TEXT NOT NULL,
    ai_text          TEXT NOT NULL,
    error_type       TEXT NOT NULL CHECK (error_type IN ('H', 'S', 'F', 'O', 'P', 'R')),
    correction       TEXT NOT NULL,
    evidence_ref     TEXT,
    created_at       TEXT NOT NULL
);
INSERT INTO report_corrections_new
    (id, intervention_id, section, ai_text, error_type, correction,
     evidence_ref, created_at)
SELECT id, intervention_id, section, ai_text, error_type, correction,
       evidence_ref, created_at
FROM report_corrections;
DROP TABLE report_corrections;
ALTER TABLE report_corrections_new RENAME TO report_corrections;

-- Index (recréés : DROP TABLE supprime ceux de l'ancienne table) ---------------
CREATE INDEX idx_events_intervention      ON events (intervention_id);
CREATE INDEX idx_events_ts                ON events (ts_utc);
CREATE INDEX idx_approvals_intervention   ON approvals (intervention_id);
CREATE INDEX idx_approvals_event          ON approvals (event_id, intervention_id);
CREATE INDEX idx_evidences_intervention   ON evidences (intervention_id);
CREATE INDEX idx_evidences_sha256         ON evidences (sha256);
CREATE INDEX idx_findings_intervention    ON findings (intervention_id);
CREATE INDEX idx_findings_evidence        ON findings (evidence_id, intervention_id);
CREATE INDEX idx_evaluations_intervention ON evaluations (intervention_id);
CREATE INDEX idx_evaluations_event        ON evaluations (event_id, intervention_id);
CREATE INDEX idx_corrections_intervention ON report_corrections (intervention_id);

-- H2 : protection de la chaîne de conservation des preuves ---------------------
CREATE TRIGGER evidences_no_delete
BEFORE DELETE ON evidences
BEGIN
    SELECT RAISE(ABORT, 'evidences : suppression interdite (chaine de conservation)');
END;

CREATE TRIGGER evidences_immutable_provenance
BEFORE UPDATE OF id, intervention_id, description, source_ref, collected_at,
                 sha256, file_path, mime, collected_by, created_at
ON evidences
BEGIN
    SELECT RAISE(ABORT, 'evidences : champs de provenance et empreinte immuables');
END;
