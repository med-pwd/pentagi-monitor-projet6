-- Migration 0004 — D3 : la table events devient « append-only ».
--
-- Un événement enregistré ne peut plus être modifié ni supprimé, y compris
-- par une requête SQL directe qui contournerait les repositories Python.
--
-- 1. events_no_update / events_no_delete : refus de tout UPDATE / DELETE
--    (couvre aussi l'UPSERT « ON CONFLICT DO UPDATE »).
-- 2. Gardes BEFORE INSERT, une par clé unique de events : sans elles, un
--    « INSERT OR REPLACE » / « REPLACE INTO » supprimerait la ligne existante
--    en conflit SANS déclencher events_no_delete (SQLite ne déclenche les
--    triggers DELETE d'un REPLACE que si PRAGMA recursive_triggers est actif,
--    ce qu'un client SQL externe ne ferait pas). Toute insertion en conflit
--    est donc refusée, quelle que soit la clause OR … utilisée.
--    Les messages contiennent « events.<colonne> » : la couche Python les
--    traduit en DuplicateEventError comme les violations UNIQUE d'origine.
--
-- Aucune table n'est reconstruite, aucune donnée n'est lue ni modifiée.
-- Les contraintes H1, H2, H3 restent en place (défense en profondeur).
-- Une future migration qui devrait reconstruire events DEVRA recréer ces
-- triggers (un test vérifie leur présence à la dernière version).

CREATE TRIGGER events_no_update
BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : modification interdite');
END;

CREATE TRIGGER events_no_delete
BEFORE DELETE ON events
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : suppression interdite');
END;

CREATE TRIGGER events_insert_guard_id
BEFORE INSERT ON events
WHEN EXISTS (SELECT 1 FROM events WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : identifiant deja present (events.id)');
END;

CREATE TRIGGER events_insert_guard_external_id
BEFORE INSERT ON events
WHEN NEW.external_id IS NOT NULL
 AND EXISTS (SELECT 1 FROM events
             WHERE intervention_id = NEW.intervention_id
               AND external_id = NEW.external_id)
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : external_id deja present (events.external_id)');
END;

CREATE TRIGGER events_insert_guard_content_hash
BEFORE INSERT ON events
WHEN NEW.content_hash IS NOT NULL
 AND EXISTS (SELECT 1 FROM events
             WHERE intervention_id = NEW.intervention_id
               AND content_hash = NEW.content_hash)
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : contenu deja present (events.content_hash)');
END;

CREATE TRIGGER events_insert_guard_import_row
BEFORE INSERT ON events
WHEN NEW.import_batch_id IS NOT NULL
 AND EXISTS (SELECT 1 FROM events
             WHERE import_batch_id = NEW.import_batch_id
               AND import_row = NEW.import_row)
BEGIN
    SELECT RAISE(ABORT, 'events append-only (D3) : ligne de lot deja importee (events.import_row)');
END;
