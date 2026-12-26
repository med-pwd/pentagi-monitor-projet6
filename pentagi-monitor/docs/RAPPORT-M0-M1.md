# Rapport final — M0 + M1 · PentAGI Monitor

> Phase d'initialisation du projet (M0) et socle données (M1). Application
> d'observation et d'audit **en lecture seule** de l'expérimentation PentAGI.

## 1. Fichiers créés

```
pentagi-monitor/
├── app.py                      # point d'entrée Streamlit (lecture seule)
├── requirements.txt
├── pyproject.toml              # config pytest (pythonpath, testpaths)
├── README.md
├── .env.example
├── .gitignore
├── core/
│   ├── __init__.py
│   └── config.py               # configuration centralisée (.env)
├── models/
│   ├── __init__.py             # expose les 7 modèles
│   ├── common.py               # helpers : UUID, horodatage UTC, validations
│   ├── intervention.py · event.py · approval.py · evidence.py
│   ├── finding.py · evaluation.py · report_correction.py
├── database/
│   ├── __init__.py
│   ├── connection.py           # connexion SQLite (WAL, FK, transactions)
│   ├── schema.sql              # 7 tables + contraintes + index
│   └── repositories/
│       ├── __init__.py
│       └── intervention_repository.py
├── integrations/__init__.py    # (M3+ : import manuel puis API/DB vérifiée)
├── services/__init__.py        # (M5+)
├── pages/.gitkeep              # (M2+ : pages d'audit Streamlit)
├── evidence/.gitkeep · reports/.gitkeep · data/.gitkeep
└── tests/
    ├── __init__.py · conftest.py
    ├── test_intervention_repository.py
    └── test_connection.py
```

## 2. Architecture

Couches séparées, du plus bas au plus haut :
`core.config` → `models` (contrat de données) → `database` (connexion + schéma +
repositories) → *services* et *pages* (à venir). Aucune logique d'interface dans
les couches de données.

## 3. Modèles implémentés (`@dataclass`)

`Intervention`, `Event`, `Approval`, `Evidence`, `Finding`, `Evaluation`,
`ReportCorrection`. Chacun : identifiant **UUID**, horodatages **UTC ISO-8601**,
types explicites, **validation** dans `__post_init__`, statuts/catégories
contrôlés.

## 4. Schéma relationnel (`database/schema.sql`)

7 tables rattachées à `interventions`. Clés primaires `TEXT` (UUID), **clés
étrangères** (`ON DELETE CASCADE` / `SET NULL`), contraintes **NOT NULL**,
contraintes **CHECK** sur chaque statut/catégorie, **index** sur les clés
d'accès. Dédoublonnage via `UNIQUE (intervention_id, external_id)` sur `events`.
Les preuves conservent **SHA-256 + chemin** en base ; le **fichier reste hors
base** (jamais de BLOB).

## 5. Méthodes du `InterventionRepository`

`create` · `get_by_id` · `get_all` · `update` · `delete` · `exists`.
Requêtes **100 % paramétrées**, via la couche de connexion, sans logique Streamlit.

## 6. Commandes exécutées

```bash
python -m pip install python-dotenv pytest
python -m pytest -q
```

> `python -m venv` a échoué sur `ensurepip` (souci Windows connu) ; le Python
> système a servi à valider. Sur une machine standard, un venv normal fonctionne
> (sinon `py -m venv .venv`).

## 7. Résultats des tests

```
14 passed in 0.49s
```

Couverts : CRUD du repository, validation, rejet des données invalides, id
inexistant, persistance entre instances ; **connexion** : 7 tables créées,
**WAL actif**, **foreign_keys = ON**, cascade FK. Chaque test utilise une **base
temporaire isolée** (`tmp_path`), jamais la base de développement.

Vérification d'initialisation réelle :
```
TABLES : approvals, evaluations, events, evidences, findings, interventions, report_corrections
WAL    : wal | FK : 1
```

## 8. Problèmes restants / notes

- `Finding` référence une preuve via un **FK optionnel** (`evidence_id`) ; une
  table de liaison *n→n* pourra être ajoutée en M2 si nécessaire.
- Ajouts justifiés hors arborescence initiale : `pyproject.toml`,
  `models/common.py`, `tests/conftest.py`, `tests/test_connection.py`.
- Dépôt Git non encore initialisé (à faire à la mise sur GitHub).

## 9. Prochaines tâches recommandées (M2)

1. **Fixtures** : jeu de données fictif au format du contrat (pour le dashboard).
2. **Coquille Streamlit** + page **Overview** branchée sur les fixtures.
3. Repositories des autres entités (`event`, `evidence`, …) sur le même modèle.
4. **Membre 2** : produire un **échantillon réel** PentAGI et le mapper au contrat.

## Critères de validation M0 + M1

- [x] Tous les fichiers prévus existent
- [x] Les 7 modèles sont implémentés
- [x] Les 7 tables SQLite sont initialisables
- [x] Le mode WAL fonctionne
- [x] Les clés étrangères sont activées
- [x] `InterventionRepository` fonctionne
- [x] Tous les tests passent (14/14)
- [x] La base temporaire est isolée des données de développement
- [x] Le README explique l'installation et le lancement
