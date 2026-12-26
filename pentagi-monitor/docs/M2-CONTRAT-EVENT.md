# M2 — Contrat de données `Event` et import d'événements

> Public : équipe PentAGI Monitor (en particulier le membre chargé de produire
> un échantillon réel PentAGI et de le convertir à ce contrat).

## 1. Ce qui est vérifié et ce qui ne l'est pas

- **Aucun échantillon réel PentAGI n'est disponible** dans le dépôt. L'API
  GraphQL, la base Postgres et les logs de PentAGI restent **« à vérifier »**
  (voir `architecture-monitor.html`).
- L'application **n'implémente aucun format natif PentAGI** et n'appelle
  aucun endpoint. Elle importe uniquement des fichiers **au contrat interne**
  ci-dessous. Un export réel devra d'abord être converti à ce contrat.
- Les fichiers de `docs/examples/` sont **fictifs** et servent uniquement à
  illustrer le format (ils sont importés par les tests).

## 2. Champs d'un événement

| Champ | Obligatoire | Règle |
|---|---|---|
| `source` | oui | `manual`, `api`, `db` ou `log` (insensible à la casse) |
| `ts_utc` | oui | ISO 8601 **avec fuseau** (`Z` ou `+01:00`…). Stocké en UTC `YYYY-MM-DDTHH:MM:SS.mmmZ`. Refusé : sans fuseau, invalide, ou plus de 5 min dans le futur. |
| `type` | oui | `recon`, `tool_call`, `exploit`, `post_exploit`, `approval`, `finding`, `report`, `other` |
| `actor` | oui | texte non vide (ex. `agent`, `human`, `tool:nmap`), 256 caractères max. |
| `description` | oui | texte non vide, 10 000 caractères max. |
| `status` | non | `success`, `failure`, `partial`, `blocked`, `unknown` (défaut). Les libellés du journal des actions sont acceptés : `succès`, `échec`, `partiel`, `bloqué`. |
| `external_id` | non | identifiant d'origine, unique par intervention, 256 caractères max. |
| `intervention_id` | non | s'il est présent, il doit être **identique** à l'intervention choisie pour l'import, sinon la ligne est rejetée. |
| `raw` | non | données d'origine libres. |

Toute autre clé est **conservée** : l'enregistrement d'origine complet est
stocké tel quel dans `events.raw` (JSON).

## 3. Formats de fichier

- **JSON** : un **tableau** d'objets, un objet par événement.
- **CSV** : une ligne d'en-têtes reprenant les noms des champs ; colonnes
  obligatoires : `source`, `ts_utc`, `type`, `actor`, `description`.
  Séparateur `,` ou `;`, encodage UTF-8 (BOM toléré). Cellule vide = absente.
- Limites : 10 Mo et 50 000 lignes par fichier.

## 4. Dédoublonnage et idempotence

Pour chaque ligne, dans l'intervention cible :

1. `external_id` déjà connu **avec le même contenu** → doublon ignoré ;
2. `external_id` déjà connu **avec un contenu différent** → **erreur de
   conflit** (l'événement existant n'est jamais modifié) ;
3. sinon, même **empreinte de contenu** (SHA-256 de instant UTC, type,
   acteur, description) → doublon ignoré ;
4. sinon → inséré.

Les mêmes règles s'appliquent entre les lignes d'un même fichier. Réimporter
un fichier — ou le même contenu en JSON puis en CSV — n'ajoute donc aucun
événement. Les contraintes `UNIQUE (intervention_id, external_id)` et
`UNIQUE (intervention_id, content_hash)` le garantissent aussi en base.

## 5. Traçabilité

- Chaque tentative d'import crée un **lot** `import_batches` **immuable** :
  nom du fichier (sans chemin), SHA-256 et taille, format, opérateur, dates,
  compteurs (insérés / doublons / erreurs) et erreurs détaillées par ligne.
- Statut du lot : `completed` (aucune erreur), `completed_with_errors`
  (lignes invalides rejetées, lignes valides importées), `failed` (fichier
  illisible ou aucune ligne valide).
- Chaque événement importé garde `import_batch_id` + `import_row` (ligne
  d'origine). Un événement saisi dans l'application a ces deux champs à NULL :
  c'est ce qui distingue **importé** et **manuel**.
- Lot et événements sont écrits dans **une seule transaction** : en cas de
  panne, rien n'est écrit.
- Un événement n'est jamais modifié ni supprimé : depuis la migration 0004 (D3),
  la base elle-même refuse tout UPDATE, DELETE, INSERT OR REPLACE / REPLACE INTO
  et UPSERT sur `events`, même en SQL direct hors de l'application. La
  suppression d'un de ces triggers est détectée au démarrage (`SchemaDriftError`).

## 6. Schéma (migration 0003)

`0003_event_management.sql` ajoute la table `import_batches` et les colonnes
`status`, `content_hash`, `import_batch_id`, `import_row` à `events`. Les
événements existants sont conservés à l'identique (`status = 'unknown'`,
provenance NULL). Un précontrôle refuse la migration si un `external_id`
existant est vide.
