"""Migration 0003 (M2) appliquée à une base v2 AVEC données : rien n'est perdu."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from database.connection import Database
from database.errors import MigrationPrecheckError
from database.migrator import MigrationRunner
from tests.helpers import (
    file_sha256,
    insert_event,
    journal,
    make_settings,
    pragma_value,
    seed_dataset,
    table_columns,
    table_rows,
)


def _v2_database(tmp_path: Path, migrations_copy: Path, seed) -> tuple[Database, Path]:
    """Base versionnée en v2 (0003 mise de côté), remplie par ``seed``."""
    parked = tmp_path / "parked"
    parked.mkdir()
    later = [p for p in migrations_copy.iterdir() if int(p.name[:4]) >= 3]  # 0003 et suivantes
    for path in later:
        path.rename(parked / path.name)
    settings = make_settings(tmp_path, migrations_dir=migrations_copy)
    db = Database(settings)
    runner = MigrationRunner(db)
    conn = db.open_connection()
    try:
        assert runner._create_fresh(conn, runner.migrations) is True
    finally:
        conn.close()
    with db.transaction() as conn:
        seed(conn)
    for path in later:
        (parked / path.name).rename(path)
    return db, settings.db_path


def test_v2_data_is_preserved_and_gets_neutral_provenance(tmp_path, migrations_copy):
    ids: dict[str, str] = {}
    db, path = _v2_database(tmp_path, migrations_copy, lambda c: ids.update(seed_dataset(c)))
    columns = table_columns(path)
    before = table_rows(path, columns)

    report = db.initialize(allow_upgrade=True)

    assert report.applied[0] == "0003_event_management"
    assert report.applied == [m.label for m in MigrationRunner(db).migrations[2:]]
    assert report.backup is not None and report.backup.integrity == "ok"
    assert table_rows(path, columns) == before  # colonnes d'origine intactes
    conn = sqlite3.connect(str(path))
    try:
        new_values = conn.execute(
            "SELECT DISTINCT status, content_hash, import_batch_id, import_row FROM events").fetchall()
        assert new_values == [("unknown", None, None, None)]
        # Les liens H3 vers les events reconstruits sont toujours valides.
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        linked = conn.execute(
            "SELECT COUNT(*) FROM approvals a JOIN events e "
            "ON e.id = a.event_id AND e.intervention_id = a.intervention_id").fetchone()[0]
        assert linked == 2
    finally:
        conn.close()
    assert [r[0] for r in journal(path)] == list(range(1, len(MigrationRunner(db).migrations) + 1))


def test_blank_external_id_blocks_0003_without_modification(tmp_path, migrations_copy):
    def seed(conn):
        ids = seed_dataset(conn)
        insert_event(conn, ids["i1"], external_id="   ")

    db, path = _v2_database(tmp_path, migrations_copy, seed)
    digest = file_sha256(path)
    with pytest.raises(MigrationPrecheckError, match="external_id vide"):
        db.initialize(allow_upgrade=True)
    assert file_sha256(path) == digest
    assert pragma_value(path, "user_version") == 2
    assert not (tmp_path / "backups").exists()  # précontrôle AVANT la sauvegarde
