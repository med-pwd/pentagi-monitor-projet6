"""Fixtures partagées : bases SQLite temporaires et isolées, par test.

La base de développement (data/monitor.db) n'est jamais touchée par les tests :
* chaque fixture construit ses Settings dans ``tmp_path`` ;
* une garde ``autouse`` redirige en plus toutes les variables d'environnement de
  chemins vers ``tmp_path``, pour qu'un appel accidentel à ``get_settings()`` ou
  ``Database()`` ne puisse pas atteindre la base réelle (défense en profondeur).
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from database.connection import Database
from database.repositories.intervention_repository import InterventionRepository
from tests.helpers import MIGRATIONS_DIR, make_settings


@pytest.fixture(autouse=True)
def _isolate_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    guard = tmp_path / "env-guard"
    monkeypatch.setenv("PENTAGI_MONITOR_DB", str(guard / "guard.db"))
    monkeypatch.setenv("PENTAGI_MONITOR_EVIDENCE_DIR", str(guard / "evidence"))
    monkeypatch.setenv("PENTAGI_MONITOR_REPORTS_DIR", str(guard / "reports"))
    monkeypatch.setenv("PENTAGI_MONITOR_BACKUP_DIR", str(guard / "backups"))
    monkeypatch.delenv("PENTAGI_MONITOR_ALLOWED_TARGETS", raising=False)


@pytest.fixture
def db(tmp_path: Path) -> Database:
    """Base SQLite temporaire, migrée à la dernière version, propre à chaque test."""
    database = Database(make_settings(tmp_path))
    database.initialize()
    return database


@pytest.fixture
def repo(db: Database) -> InterventionRepository:
    return InterventionRepository(db)


@pytest.fixture
def migrations_copy(tmp_path: Path) -> Path:
    """Copie modifiable des migrations (injection de pannes, altération de checksum)."""
    target = tmp_path / "migrations"
    target.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        shutil.copyfile(path, target / path.name)
    return target
