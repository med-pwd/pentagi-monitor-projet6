-- index idx_approvals_event
CREATE INDEX idx_approvals_event        ON approvals (event_id, intervention_id);

-- index idx_approvals_intervention
CREATE INDEX idx_approvals_intervention ON approvals (intervention_id);

-- index idx_corrections_intervention
CREATE INDEX idx_corrections_intervention ON report_corrections (intervention_id);

-- index idx_custody_intervention
CREATE INDEX idx_custody_intervention ON custody_events (intervention_id);

-- index idx_evaluations_event
CREATE INDEX idx_evaluations_event        ON evaluations (event_id, intervention_id);

-- index idx_evaluations_intervention
CREATE INDEX idx_evaluations_intervention ON evaluations (intervention_id);

-- index idx_events_batch
CREATE INDEX idx_events_batch        ON events (import_batch_id, intervention_id);

-- index idx_events_intervention
CREATE INDEX idx_events_intervention ON events (intervention_id);

-- index idx_events_ts
CREATE INDEX idx_events_ts           ON events (ts_utc);

-- index idx_evidence_event_links_event
CREATE INDEX idx_evidence_event_links_event ON evidence_event_links (event_id, intervention_id);

-- index idx_evidence_finding_links_finding
CREATE INDEX idx_evidence_finding_links_finding ON evidence_finding_links (finding_id, intervention_id);

-- index idx_evidences_intervention
CREATE INDEX idx_evidences_intervention   ON evidences (intervention_id);

-- index idx_evidences_sha256
CREATE INDEX idx_evidences_sha256         ON evidences (sha256);

-- index idx_findings_evidence
CREATE INDEX idx_findings_evidence        ON findings (evidence_id, intervention_id);

-- index idx_findings_intervention
CREATE INDEX idx_findings_intervention    ON findings (intervention_id);

-- index idx_import_batches_intervention
CREATE INDEX idx_import_batches_intervention ON import_batches (intervention_id);

-- index idx_import_batches_sha256
CREATE INDEX idx_import_batches_sha256       ON import_batches (file_sha256);

-- index ux_evidences_content
CREATE UNIQUE INDEX ux_evidences_content
    ON evidences (intervention_id, sha256);

-- index ux_evidences_reference
CREATE UNIQUE INDEX ux_evidences_reference
    ON evidences (intervention_id, reference) WHERE reference IS NOT NULL;

-- index ux_findings_id_intervention
CREATE UNIQUE INDEX ux_findings_id_intervention ON findings (id, intervention_id);

-- table approvals
CREATE TABLE "approvals" (
    id                 TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id    TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    event_id           TEXT,
    proposed_action    TEXT NOT NULL,
    decision           TEXT NOT NULL CHECK (decision IN ('approved', 'refused', 'na')),
    decided_by         TEXT NOT NULL,
    decided_at         TEXT NOT NULL,
    reason             TEXT,
    supersedes_id      TEXT CHECK (supersedes_id IS NULL OR supersedes_id <> id),
    correction_reason  TEXT,
    created_at         TEXT NOT NULL,
    CHECK ((supersedes_id IS NULL) = (correction_reason IS NULL)),
    CHECK (correction_reason IS NULL OR length(trim(correction_reason)) > 0),
    UNIQUE (supersedes_id),
    UNIQUE (id, intervention_id),
    -- H3 : l'event référencé appartient à la même intervention.
    FOREIGN KEY (event_id, intervention_id)
        REFERENCES events (id, intervention_id) ON DELETE RESTRICT,
    -- La décision remplacée appartient à la même intervention.
    FOREIGN KEY (supersedes_id, intervention_id)
        REFERENCES approvals (id, intervention_id) ON DELETE RESTRICT
);

-- table custody_events
CREATE TABLE custody_events (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    evidence_id      TEXT NOT NULL,
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    seq              INTEGER NOT NULL CHECK (seq >= 1),
    action           TEXT NOT NULL
                     CHECK (action IN ('collected', 'registered', 'verified',
                                       'verification_failed', 'accessed', 'exported',
                                       'transferred', 'linked', 'note')),
    actor            TEXT NOT NULL CHECK (length(trim(actor)) > 0),
    ts_utc           TEXT NOT NULL,
    holder           TEXT,
    sha256_observed  TEXT CHECK (sha256_observed IS NULL OR length(sha256_observed) = 64),
    details          TEXT,
    previous_hash    TEXT CHECK (previous_hash IS NULL OR length(previous_hash) = 64),
    entry_hash       TEXT NOT NULL CHECK (length(entry_hash) = 64),
    created_at       TEXT NOT NULL,
    CHECK ((seq = 1) = (previous_hash IS NULL)),
    UNIQUE (evidence_id, seq),
    FOREIGN KEY (evidence_id, intervention_id)
        REFERENCES evidences (id, intervention_id) ON DELETE RESTRICT
);

-- table evaluations
CREATE TABLE "evaluations" (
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

-- table events
CREATE TABLE "events" (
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

-- table evidence_event_links
CREATE TABLE evidence_event_links (
    evidence_id      TEXT NOT NULL CHECK (length(trim(evidence_id)) > 0),
    event_id         TEXT NOT NULL CHECK (length(trim(event_id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    linked_by        TEXT NOT NULL CHECK (length(trim(linked_by)) > 0),
    linked_at        TEXT NOT NULL,
    reason           TEXT,
    PRIMARY KEY (evidence_id, event_id),
    FOREIGN KEY (evidence_id, intervention_id)
        REFERENCES evidences (id, intervention_id) ON DELETE RESTRICT,
    FOREIGN KEY (event_id, intervention_id)
        REFERENCES events (id, intervention_id) ON DELETE RESTRICT
);

-- table evidence_finding_links
CREATE TABLE evidence_finding_links (
    evidence_id      TEXT NOT NULL CHECK (length(trim(evidence_id)) > 0),
    finding_id       TEXT NOT NULL CHECK (length(trim(finding_id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    linked_by        TEXT NOT NULL CHECK (length(trim(linked_by)) > 0),
    linked_at        TEXT NOT NULL,
    reason           TEXT,
    PRIMARY KEY (evidence_id, finding_id),
    FOREIGN KEY (evidence_id, intervention_id)
        REFERENCES evidences (id, intervention_id) ON DELETE RESTRICT,
    FOREIGN KEY (finding_id, intervention_id)
        REFERENCES findings (id, intervention_id) ON DELETE RESTRICT
);

-- table evidences
CREATE TABLE "evidences" (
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
    created_at       TEXT NOT NULL, reference TEXT
    CHECK (reference IS NULL OR (reference GLOB 'P-[0-9]*'
                                 AND substr(reference, 3) NOT GLOB '*[^0-9]*'
                                 AND length(reference) BETWEEN 4 AND 12)), original_name TEXT, file_size INTEGER CHECK (file_size IS NULL OR file_size >= 0), tool TEXT,
    -- H3 : cible de la clé étrangère composite (findings).
    UNIQUE (id, intervention_id)
);

-- table findings
CREATE TABLE "findings" (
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

-- table import_batches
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

-- table interventions
CREATE TABLE "interventions" (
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

-- table report_corrections
CREATE TABLE "report_corrections" (
    id               TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    intervention_id  TEXT NOT NULL REFERENCES interventions(id) ON DELETE RESTRICT,
    section          TEXT NOT NULL,
    ai_text          TEXT NOT NULL,
    error_type       TEXT NOT NULL CHECK (error_type IN ('H', 'S', 'F', 'O', 'P', 'R')),
    correction       TEXT NOT NULL,
    evidence_ref     TEXT,
    created_at       TEXT NOT NULL
);

-- table schema_migrations
CREATE TABLE schema_migrations (
    version       INTEGER PRIMARY KEY CHECK (version > 0),
    name          TEXT    NOT NULL CHECK (length(name) > 0),
    checksum      TEXT    NOT NULL CHECK (length(checksum) = 64),
    schema_hash   TEXT    NOT NULL CHECK (length(schema_hash) = 64),
    applied_at    TEXT    NOT NULL,
    execution_ms  INTEGER NOT NULL CHECK (execution_ms >= 0),
    baseline      INTEGER NOT NULL DEFAULT 0 CHECK (baseline IN (0, 1))
);

-- trigger approvals_insert_guard_id
CREATE TRIGGER approvals_insert_guard_id
BEFORE INSERT ON approvals
WHEN EXISTS (SELECT 1 FROM approvals WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'approvals append-only (D3) : identifiant deja present (approvals.id)');
END;

-- trigger approvals_insert_guard_supersedes
CREATE TRIGGER approvals_insert_guard_supersedes
BEFORE INSERT ON approvals
WHEN NEW.supersedes_id IS NOT NULL
 AND EXISTS (SELECT 1 FROM approvals WHERE supersedes_id = NEW.supersedes_id)
BEGIN
    SELECT RAISE(ABORT, 'approvals append-only (D3) : decision deja corrigee (approvals.supersedes_id)');
END;

-- trigger approvals_no_delete
CREATE TRIGGER approvals_no_delete
BEFORE DELETE ON approvals
BEGIN
    SELECT RAISE(ABORT, 'approvals append-only (D3) : suppression interdite');
END;

-- trigger approvals_no_update
CREATE TRIGGER approvals_no_update
BEFORE UPDATE ON approvals
BEGIN
    SELECT RAISE(ABORT, 'approvals append-only (D3) : modification interdite, ajoutez une correction');
END;

-- trigger custody_events_chain_guard
CREATE TRIGGER custody_events_chain_guard
BEFORE INSERT ON custody_events
WHEN NEW.seq <> COALESCE((SELECT MAX(seq) FROM custody_events
                          WHERE evidence_id = NEW.evidence_id), 0) + 1
  OR (NEW.seq > 1 AND NEW.previous_hash IS NOT
      (SELECT entry_hash FROM custody_events
        WHERE evidence_id = NEW.evidence_id AND seq = NEW.seq - 1))
BEGIN
    SELECT RAISE(ABORT, 'custody_events : chaine de conservation rompue (sequence ou chainage)');
END;

-- trigger custody_events_insert_guard_id
CREATE TRIGGER custody_events_insert_guard_id
BEFORE INSERT ON custody_events
WHEN EXISTS (SELECT 1 FROM custody_events WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'custody_events append-only : identifiant deja present');
END;

-- trigger custody_events_no_delete
CREATE TRIGGER custody_events_no_delete
BEFORE DELETE ON custody_events
BEGIN
    SELECT RAISE(ABORT, 'custody_events append-only : suppression interdite');
END;

-- trigger custody_events_no_update
CREATE TRIGGER custody_events_no_update
BEFORE UPDATE ON custody_events
BEGIN
    SELECT RAISE(ABORT, 'custody_events append-only : modification interdite');
END;

-- trigger events_insert_guard_content_hash
CREATE TRIGGER events_insert_guard_content_hash
BEFORE INSERT ON events
WHEN NEW.content_hash IS NOT NULL
 AND EXISTS (SELECT 1 FROM events
             WHERE intervention_id = NEW.intervention_id
               AND content_hash = NEW.content_hash)
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : contenu deja present (events.content_hash)');
END;

-- trigger events_insert_guard_external_id
CREATE TRIGGER events_insert_guard_external_id
BEFORE INSERT ON events
WHEN NEW.external_id IS NOT NULL
 AND EXISTS (SELECT 1 FROM events
             WHERE intervention_id = NEW.intervention_id
               AND external_id = NEW.external_id)
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : external_id deja present (events.external_id)');
END;

-- trigger events_insert_guard_id
CREATE TRIGGER events_insert_guard_id
BEFORE INSERT ON events
WHEN EXISTS (SELECT 1 FROM events WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : identifiant deja present (events.id)');
END;

-- trigger events_insert_guard_import_row
CREATE TRIGGER events_insert_guard_import_row
BEFORE INSERT ON events
WHEN NEW.import_batch_id IS NOT NULL
 AND EXISTS (SELECT 1 FROM events
             WHERE import_batch_id = NEW.import_batch_id
               AND import_row = NEW.import_row)
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : ligne de lot deja importee (events.import_row)');
END;

-- trigger events_no_delete
CREATE TRIGGER events_no_delete
BEFORE DELETE ON events
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : suppression interdite');
END;

-- trigger events_no_update
CREATE TRIGGER events_no_update
BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : modification interdite');
END;

-- trigger evidence_event_links_insert_guard
CREATE TRIGGER evidence_event_links_insert_guard BEFORE INSERT ON evidence_event_links
WHEN EXISTS (SELECT 1 FROM evidence_event_links
             WHERE evidence_id = NEW.evidence_id AND event_id = NEW.event_id)
BEGIN SELECT RAISE(ABORT, 'evidence_event_links append-only : lien deja present'); END;

-- trigger evidence_event_links_no_delete
CREATE TRIGGER evidence_event_links_no_delete BEFORE DELETE ON evidence_event_links
BEGIN SELECT RAISE(ABORT, 'evidence_event_links append-only : suppression interdite'); END;

-- trigger evidence_event_links_no_update
CREATE TRIGGER evidence_event_links_no_update BEFORE UPDATE ON evidence_event_links
BEGIN SELECT RAISE(ABORT, 'evidence_event_links append-only : modification interdite'); END;

-- trigger evidence_finding_links_insert_guard
CREATE TRIGGER evidence_finding_links_insert_guard BEFORE INSERT ON evidence_finding_links
WHEN EXISTS (SELECT 1 FROM evidence_finding_links
             WHERE evidence_id = NEW.evidence_id AND finding_id = NEW.finding_id)
BEGIN SELECT RAISE(ABORT, 'evidence_finding_links append-only : lien deja present'); END;

-- trigger evidence_finding_links_no_delete
CREATE TRIGGER evidence_finding_links_no_delete BEFORE DELETE ON evidence_finding_links
BEGIN SELECT RAISE(ABORT, 'evidence_finding_links append-only : suppression interdite'); END;

-- trigger evidence_finding_links_no_update
CREATE TRIGGER evidence_finding_links_no_update BEFORE UPDATE ON evidence_finding_links
BEGIN SELECT RAISE(ABORT, 'evidence_finding_links append-only : modification interdite'); END;

-- trigger evidences_immutable_provenance
CREATE TRIGGER evidences_immutable_provenance
BEFORE UPDATE OF id, intervention_id, description, source_ref, collected_at,
                 sha256, file_path, mime, collected_by, created_at,
                 original_name, file_size, tool
ON evidences
BEGIN
    SELECT RAISE(ABORT, 'evidences : champs de provenance et empreinte immuables');
END;

-- trigger evidences_no_delete
CREATE TRIGGER evidences_no_delete
BEFORE DELETE ON evidences
BEGIN
    SELECT RAISE(ABORT, 'evidences : suppression interdite (chaine de conservation)');
END;

-- trigger evidences_reference_set_once
CREATE TRIGGER evidences_reference_set_once
BEFORE UPDATE OF reference ON evidences
WHEN OLD.reference IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'evidences : reference deja attribuee, champs de provenance et empreinte immuables');
END;

-- trigger import_batches_no_delete
CREATE TRIGGER import_batches_no_delete
BEFORE DELETE ON import_batches
BEGIN
    SELECT RAISE(ABORT, 'import_batches : suppression interdite (journal d''import)');
END;

-- trigger import_batches_no_update
CREATE TRIGGER import_batches_no_update
BEFORE UPDATE ON import_batches
BEGIN
    SELECT RAISE(ABORT, 'import_batches : journal d''import non modifiable');
END;
