-- Précontrôle de la migration 0005 (lecture seule, exécuté sur le schéma v4).
-- Une ligne retournée bloque la migration sans rien modifier.
-- Colonnes attendues : table_name, row_ref, reason.

SELECT 'evidences' AS table_name, e.id AS row_ref,
       'meme SHA-256 deja enregistre dans l''intervention (doublon de preuve) : ' || e.sha256 AS reason
FROM evidences e
WHERE EXISTS (SELECT 1 FROM evidences o
              WHERE o.intervention_id = e.intervention_id
                AND o.sha256 = e.sha256
                AND o.rowid < e.rowid);
