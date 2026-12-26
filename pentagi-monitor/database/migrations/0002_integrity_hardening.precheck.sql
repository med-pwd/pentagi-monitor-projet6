-- Précontrôle de la migration 0002 (lecture seule, exécuté sur le schéma v1).
-- Chaque ligne retournée est une donnée incompatible avec les nouvelles
-- contraintes : la migration est alors REFUSÉE, sans rien modifier ni
-- supprimer. La remédiation reste une décision humaine.
-- Colonnes attendues : table_name, row_ref, reason.

SELECT 'interventions' AS table_name, CAST(rowid AS TEXT) AS row_ref,
       'id NULL ou vide (H1)' AS reason
FROM interventions WHERE id IS NULL OR length(trim(id)) = 0
UNION ALL
SELECT 'events', CAST(rowid AS TEXT), 'id NULL ou vide (H1)'
FROM events WHERE id IS NULL OR length(trim(id)) = 0
UNION ALL
SELECT 'approvals', CAST(rowid AS TEXT), 'id NULL ou vide (H1)'
FROM approvals WHERE id IS NULL OR length(trim(id)) = 0
UNION ALL
SELECT 'evidences', CAST(rowid AS TEXT), 'id NULL ou vide (H1)'
FROM evidences WHERE id IS NULL OR length(trim(id)) = 0
UNION ALL
SELECT 'findings', CAST(rowid AS TEXT), 'id NULL ou vide (H1)'
FROM findings WHERE id IS NULL OR length(trim(id)) = 0
UNION ALL
SELECT 'evaluations', CAST(rowid AS TEXT), 'id NULL ou vide (H1)'
FROM evaluations WHERE id IS NULL OR length(trim(id)) = 0
UNION ALL
SELECT 'report_corrections', CAST(rowid AS TEXT), 'id NULL ou vide (H1)'
FROM report_corrections WHERE id IS NULL OR length(trim(id)) = 0
UNION ALL
SELECT 'approvals', a.id, 'event_id appartient a une autre intervention (H3)'
FROM approvals a JOIN events e ON e.id = a.event_id
WHERE e.intervention_id IS NOT a.intervention_id
UNION ALL
SELECT 'evaluations', v.id, 'event_id appartient a une autre intervention (H3)'
FROM evaluations v JOIN events e ON e.id = v.event_id
WHERE e.intervention_id IS NOT v.intervention_id
UNION ALL
SELECT 'findings', f.id, 'evidence_id appartient a une autre intervention (H3)'
FROM findings f JOIN evidences p ON p.id = f.evidence_id
WHERE p.intervention_id IS NOT f.intervention_id;
