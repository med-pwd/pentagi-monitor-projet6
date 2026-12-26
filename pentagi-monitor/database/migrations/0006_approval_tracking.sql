-- @foreign_keys: off
-- Migration 0006 — M5 : suivi des décisions humaines (approvals append-only).
--
-- Une décision consignée n'est JAMAIS modifiée ni supprimée (D3). Une saisie
-- erronée se corrige en AJOUTANT une nouvelle décision qui remplace l'ancienne
-- (supersedes_id) avec un motif de correction : l'historique reste complet.
--
-- Reconstruction de approvals (même procédure que 0002/0003) pour ajouter :
--   * supersedes_id      : décision remplacée (même intervention, H3) ;
--   * correction_reason  : motif de la correction (obligatoire si remplacement) ;
--   * UNIQUE (supersedes_id) : une décision est remplacée au plus une fois
--     (historique linéaire, pas de branches) ;
--   * UNIQUE (id, intervention_id) : cible de la clé étrangère composite.
-- Les lignes existantes sont copiées à l'identique (supersedes_id et
-- correction_reason à NULL). Aucune table ne référence approvals.

CREATE TABLE approvals_new (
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
INSERT INTO approvals_new
    (id, intervention_id, event_id, proposed_action, decision, decided_by,
     decided_at, reason, created_at)
SELECT id, intervention_id, event_id, proposed_action, decision, decided_by,
       decided_at, reason, created_at
FROM approvals;
DROP TABLE approvals;
ALTER TABLE approvals_new RENAME TO approvals;

CREATE INDEX idx_approvals_intervention ON approvals (intervention_id);
CREATE INDEX idx_approvals_event        ON approvals (event_id, intervention_id);

-- D3 : append-only (mêmes principes que events, migration 0004).
CREATE TRIGGER approvals_no_update
BEFORE UPDATE ON approvals
BEGIN
    SELECT RAISE(ABORT, 'approvals append-only (D3) : modification interdite, ajoutez une correction');
END;

CREATE TRIGGER approvals_no_delete
BEFORE DELETE ON approvals
BEGIN
    SELECT RAISE(ABORT, 'approvals append-only (D3) : suppression interdite');
END;

CREATE TRIGGER approvals_insert_guard_id
BEFORE INSERT ON approvals
WHEN EXISTS (SELECT 1 FROM approvals WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'approvals append-only (D3) : identifiant deja present (approvals.id)');
END;

CREATE TRIGGER approvals_insert_guard_supersedes
BEFORE INSERT ON approvals
WHEN NEW.supersedes_id IS NOT NULL
 AND EXISTS (SELECT 1 FROM approvals WHERE supersedes_id = NEW.supersedes_id)
BEGIN
    SELECT RAISE(ABORT, 'approvals append-only (D3) : decision deja corrigee (approvals.supersedes_id)');
END;
