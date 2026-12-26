-- Migration 0005 — M4 : gestion des preuves numériques et chaîne de conservation.
--
-- Aucune table existante n'est reconstruite et aucune donnée n'est modifiée :
-- seules des colonnes NULLables, des index, des triggers et de nouvelles
-- tables sont ajoutés. Les protections H1, H2, H3 et D3 restent en place.
--
-- 1. evidences : référence lisible (P-01, P-02… unique par intervention,
--    attribuable une seule fois), nom d'origine, taille, outil/agent ; un
--    même contenu (SHA-256) ne peut être enregistré deux fois dans une
--    intervention ; immuabilité étendue aux nouvelles colonnes.
-- 2. custody_events : journal de garde APPEND-ONLY et CHAÎNÉ PAR HACHAGE
--    (chaque entrée contient l'empreinte de la précédente) ; la séquence et
--    le chaînage sont imposés par la base, l'exactitude des empreintes est
--    recalculée par l'application (SQLite n'a pas de SHA-256 natif).
-- 3. evidence_event_links / evidence_finding_links : associations many-to-many
--    limitées à la même intervention (H3), append-only.

-- 1. evidences ----------------------------------------------------------------------
ALTER TABLE evidences ADD COLUMN reference TEXT
    CHECK (reference IS NULL OR (reference GLOB 'P-[0-9]*'
                                 AND substr(reference, 3) NOT GLOB '*[^0-9]*'
                                 AND length(reference) BETWEEN 4 AND 12));
ALTER TABLE evidences ADD COLUMN original_name TEXT;
ALTER TABLE evidences ADD COLUMN file_size INTEGER CHECK (file_size IS NULL OR file_size >= 0);
ALTER TABLE evidences ADD COLUMN tool TEXT;

CREATE UNIQUE INDEX ux_evidences_reference
    ON evidences (intervention_id, reference) WHERE reference IS NOT NULL;
CREATE UNIQUE INDEX ux_evidences_content
    ON evidences (intervention_id, sha256);

DROP TRIGGER evidences_immutable_provenance;
CREATE TRIGGER evidences_immutable_provenance
BEFORE UPDATE OF id, intervention_id, description, source_ref, collected_at,
                 sha256, file_path, mime, collected_by, created_at,
                 original_name, file_size, tool
ON evidences
BEGIN
    SELECT RAISE(ABORT, 'evidences : champs de provenance et empreinte immuables');
END;

-- Une référence peut être attribuée une fois (preuves antérieures à M4), jamais changée.
CREATE TRIGGER evidences_reference_set_once
BEFORE UPDATE OF reference ON evidences
WHEN OLD.reference IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'evidences : reference deja attribuee, champs de provenance et empreinte immuables');
END;

-- Cible des clés étrangères composites des liens preuve <-> constat (H3).
CREATE UNIQUE INDEX ux_findings_id_intervention ON findings (id, intervention_id);

-- 2. custody_events -------------------------------------------------------------------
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
CREATE INDEX idx_custody_intervention ON custody_events (intervention_id);

CREATE TRIGGER custody_events_no_update
BEFORE UPDATE ON custody_events
BEGIN
    SELECT RAISE(ABORT, 'custody_events append-only : modification interdite');
END;

CREATE TRIGGER custody_events_no_delete
BEFORE DELETE ON custody_events
BEGIN
    SELECT RAISE(ABORT, 'custody_events append-only : suppression interdite');
END;

CREATE TRIGGER custody_events_insert_guard_id
BEFORE INSERT ON custody_events
WHEN EXISTS (SELECT 1 FROM custody_events WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'custody_events append-only : identifiant deja present');
END;

-- Séquence continue (1, 2, 3…) et chaînage sur l'entrée précédente ; bloque
-- aussi tout REPLACE d'une entrée existante.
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

-- 3. liens ------------------------------------------------------------------------------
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
CREATE INDEX idx_evidence_event_links_event ON evidence_event_links (event_id, intervention_id);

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
CREATE INDEX idx_evidence_finding_links_finding ON evidence_finding_links (finding_id, intervention_id);

CREATE TRIGGER evidence_event_links_no_update BEFORE UPDATE ON evidence_event_links
BEGIN SELECT RAISE(ABORT, 'evidence_event_links append-only : modification interdite'); END;
CREATE TRIGGER evidence_event_links_no_delete BEFORE DELETE ON evidence_event_links
BEGIN SELECT RAISE(ABORT, 'evidence_event_links append-only : suppression interdite'); END;
CREATE TRIGGER evidence_event_links_insert_guard BEFORE INSERT ON evidence_event_links
WHEN EXISTS (SELECT 1 FROM evidence_event_links
             WHERE evidence_id = NEW.evidence_id AND event_id = NEW.event_id)
BEGIN SELECT RAISE(ABORT, 'evidence_event_links append-only : lien deja present'); END;

CREATE TRIGGER evidence_finding_links_no_update BEFORE UPDATE ON evidence_finding_links
BEGIN SELECT RAISE(ABORT, 'evidence_finding_links append-only : modification interdite'); END;
CREATE TRIGGER evidence_finding_links_no_delete BEFORE DELETE ON evidence_finding_links
BEGIN SELECT RAISE(ABORT, 'evidence_finding_links append-only : suppression interdite'); END;
CREATE TRIGGER evidence_finding_links_insert_guard BEFORE INSERT ON evidence_finding_links
WHEN EXISTS (SELECT 1 FROM evidence_finding_links
             WHERE evidence_id = NEW.evidence_id AND finding_id = NEW.finding_id)
BEGIN SELECT RAISE(ABORT, 'evidence_finding_links append-only : lien deja present'); END;
