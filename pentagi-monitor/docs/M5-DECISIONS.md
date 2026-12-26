# M5 — Suivi des décisions humaines, journal des actions, Overview

> Public : équipe PentAGI Monitor (superviseur de la run, rédacteurs du
> rapport). Référence : `livrables/journal-actions.md` (livrable 1).

## 1. Décisions humaines (Approval Tracking)

- Une décision (approuvée / refusée / N/A) est une **trace d'audit**, pas une
  autorisation technique : l'application ne pilote pas PentAGI.
- Libellés du journal acceptés : `Approuvée`, `Refusée`, `N/A`.
- Un **point d'approbation** (🔐 approuvée / refusée) **exige un motif**.
- Une décision peut porter sur un événement, ou **sans événement** quand
  l'action proposée a été refusée et n'a donc jamais été exécutée (ex. le
  scan /24 du journal) : elle apparaît alors « bloqué (non exécutée) ».
- **Une seule décision en vigueur par événement.**

## 2. Corrections sans réécriture (D3)

La table `approvals` est **append-only** depuis la migration 0006 : UPDATE,
DELETE et REPLACE sont refusés par SQLite. Une saisie erronée se corrige en
**ajoutant** une décision qui remplace la précédente (`supersedes_id`) avec un
**motif de correction obligatoire**. Règles imposées par la base :
- une décision n'est remplacée qu'une fois (historique linéaire) ;
- la décision remplacée appartient à la même intervention ;
- motif de correction présent si et seulement si remplacement.

Seule la version **en vigueur** peut être corrigée ; l'historique complet est
consultable (`ApprovalService.history`).

## 3. Journal des actions généré (livrable 1)

`ApprovalService.journal_markdown` produit le livrable à partir des données :
informations de session (intervention), journal (# · heure UTC · phase · action
· type ⚙️/🔐 · décision · motif · résultat · preuves `P-xx`), synthèse des
points d'approbation et totaux. Les lignes réunissent les événements et les
décisions sans événement, dans l'ordre chronologique ; une décision corrigée
est marquée « (corrigée) ».

## 4. Interventions et Overview

- La page d'accueil (**Overview**) permet de **créer une intervention**, de
  la faire évoluer (planifiée → en cours → terminée / interrompue, dates UTC
  posées automatiquement) et affiche indicateurs et **alertes** (preuves non
  vérifiées, chaîne rompue, actions sans décision, imports en erreur).
- L'IP cible doit être une adresse valide ; si
  `PENTAGI_MONITOR_ALLOWED_TARGETS` est configuré (ex. `10.10.10.20/32`),
  toute cible hors de ce périmètre est refusée.

## 5. D3 — état des tables d'audit

| Table | État |
|---|---|
| `events` | append-only (0004) |
| `custody_events`, liens de preuves, `import_batches` | append-only (0003, 0005) |
| `approvals` | **append-only avec corrections versionnées (0006)** |
| `evaluations`, `report_corrections` | modifiables — à traiter en M6 (révisions d'évaluation, workflow du rapport) |

## 6. Limites

- Le décideur saisi n'est pas authentifié (pas de comptes utilisateurs).
- La règle « une décision en vigueur par événement » est garantie par le
  service sous transaction `BEGIN IMMEDIATE` ; la base ne l'exprime pas seule
  (une contrainte sur « non remplacée » n'est pas exprimable en SQLite).
- La phase du journal est déduite du type d'événement (pas de phase
  « Énumération » distincte dans le contrat d'événement).
