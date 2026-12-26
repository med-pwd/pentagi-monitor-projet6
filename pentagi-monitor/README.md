# PentAGI Monitor

Application d'**observation et d'audit** de l'expérimentation PentAGI.

> ⚠️ **Lecture seule.** PentAGI Monitor n'exécute aucun test d'intrusion, ne
> déclenche aucune action sur la cible et ne modifie aucune autorisation de
> PentAGI. Les décisions humaines enregistrées sont des **traces d'audit**, pas
> des autorisations techniques.

## Objectif

Centraliser, tracer et évaluer l'exécution de l'agent :
supervision des activités, traçabilité des événements, suivi des décisions
humaines, gestion des preuves numériques (SHA-256), évaluation des résultats, et
suivi des rapports et de leurs corrections.

## Stack

Python 3.11+ · Streamlit · SQLite (mode WAL) · modèles en `@dataclass` · pytest · python-dotenv.

## Installation

```bash
# 1) Créer et activer un environnement virtuel
python -m venv .venv
# Windows :  .venv\Scripts\activate
# Linux/mac : source .venv/bin/activate

# 2) Installer les dépendances
pip install -r requirements.txt

# 3) Configurer (optionnel — des valeurs par défaut existent)
cp .env.example .env
```

## Lancer l'application

```bash
streamlit run app.py
```
Au démarrage, une base **neuve** est créée automatiquement à la dernière version
du schéma. Une base **existante** en retard n'est **jamais migrée
automatiquement** : l'application s'arrête et indique la commande à lancer.

## Schéma et migrations

Le schéma est défini par des migrations SQL numérotées et immuables
(`database/migrations/NNNN_nom.sql`), suivies par `PRAGMA user_version` et la
table `schema_migrations` (version, SHA-256 du fichier, empreinte du schéma,
date).

```bash
python -m database.migrate status            # diagnostic (lecture seule)
python -m database.migrate apply --confirm   # montée de version explicite
```

- **Sauvegarde** automatique et vérifiée (`integrity_check`, nombre de lignes)
  avant toute migration d'une base existante : `data/backups/`.
- **Atomicité** : une transaction par migration ; en cas d'échec, ROLLBACK
  complet et la base reste à la version précédente.
- **Précontrôles** : des données incompatibles bloquent la migration **sans rien
  modifier ni supprimer** ; la remédiation reste humaine.
- **Cohérence** vérifiée à chaque démarrage : `user_version` = journal, checksums
  des fichiers, empreinte du schéma, `PRAGMA foreign_key_check`, parité
  modèles/tables.
- Ne **jamais** modifier une migration appliquée (refus au démarrage) : en écrire
  une nouvelle.

Intégrité garantie par la base (migration 0002) : identifiants obligatoires,
aucune suppression en cascade (`ON DELETE RESTRICT`), preuves non supprimables et
provenance/empreinte immuables, références limitées à la même intervention.
Migration 0004 (D3) : la table `events` est **append-only** — UPDATE, DELETE,
REPLACE et UPSERT sont refusés par SQLite, même en SQL direct.

## Événements (M2) — Activity Monitor

- Page **Activity Monitor** : chronologie, filtres (intervention, période,
  source, type, statut, provenance, texte), détail et provenance d'un
  événement, import de fichiers et historique des imports.
- Import **JSON / CSV au contrat interne uniquement** (aucun format natif
  PentAGI supposé), idempotent et tracé : voir
  [`docs/M2-CONTRAT-EVENT.md`](docs/M2-CONTRAT-EVENT.md) et les exemples
  **fictifs** de `docs/examples/`.

## Preuves numériques (M4) — Evidence Management

- Coffre de preuves (copie exclusive, SHA-256 contre-vérifié, lecture seule),
  références `P-01`…, journal de garde **append-only chaîné par hachage**,
  vérification d'intégrité rejouable, export vérifié, liens événements / constats,
  registre au format du livrable 2.
- Page **Evidence Management** et CLI :
  `python -m services.evidence_cli register|verify|chain|export|list|register-md`.
- Détails, choix techniques et limites : [`docs/M4-PREUVES.md`](docs/M4-PREUVES.md).

## Décisions humaines et Overview (M5)

- Page d'accueil **Overview** : création d'interventions (IP validée, périmètre
  configurable `PENTAGI_MONITOR_ALLOWED_TARGETS`), statuts, indicateurs, alertes.
- Page **Approval Tracking** : décisions append-only, corrections versionnées,
  journal des actions (livrable 1) généré en Markdown.
- Détails : [`docs/M5-DECISIONS.md`](docs/M5-DECISIONS.md).

## Lancer les tests

```bash
pytest
```
Chaque test utilise une base SQLite **temporaire et isolée** ; la base de
développement (`data/monitor.db`) n'est jamais touchée (une garde `autouse`
redirige en plus toutes les variables de chemins vers le dossier temporaire).

## Arborescence

```text
pentagi-monitor/
├── app.py                     # point d'entrée Streamlit (lecture seule)
├── core/config.py             # configuration centralisée (.env)
├── models/                    # 7 modèles @dataclass (contrat de données)
├── database/
│   ├── connection.py          # connexion SQLite (WAL, foreign_keys, transactions)
│   ├── migrations/            # migrations SQL numérotées (+ précontrôles)
│   ├── migrator.py            # moteur de migration (version, atomicité, cohérence)
│   ├── migrate.py             # CLI : status / apply --confirm
│   ├── errors.py              # exceptions de la couche données
│   └── repositories/          # accès aux données (ex. InterventionRepository)
├── integrations/              # import de fichiers au contrat (JSON / CSV)
├── services/                  # normalisation, service événements, logique de page
├── pages/                     # pages Streamlit (Activity Monitor)
├── evidence/                  # fichiers de preuves (hors base, gitignorés)
├── reports/                   # rapports (gitignorés)
└── tests/                     # tests pytest
```

## Modèle de données

Sept entités rattachées à une **intervention** : `events`, `approvals`,
`evidences`, `findings`, `evaluations`, `report_corrections`. Horodatage en
**UTC ISO 8601**, identifiants en **UUID**. Les fichiers de preuves sont stockés
sur le disque ; SQLite conserve leurs **métadonnées, provenance et empreinte
SHA-256** (jamais le fichier en BLOB).

## Sécurité & périmètre

- Aucun secret dans le code ni dans le dépôt (`.env` est gitignoré).
- Aucun endpoint PentAGI supposé : l'intégration réelle sera ajoutée après
  vérification du format réellement exposé. Un **import manuel** par fichiers est
  prévu en attendant.
- Toute expérimentation reste dans le laboratoire isolé autorisé.
