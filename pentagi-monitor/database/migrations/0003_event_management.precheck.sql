-- Précontrôle de la migration 0003 (lecture seule, exécuté sur le schéma v2).
-- Toute ligne retournée bloque la migration sans rien modifier.
-- Colonnes attendues : table_name, row_ref, reason.

SELECT 'events' AS table_name, id AS row_ref,
       'external_id vide : nouvelle contrainte non vide (M2)' AS reason
FROM events
WHERE external_id IS NOT NULL AND length(trim(external_id)) = 0;
