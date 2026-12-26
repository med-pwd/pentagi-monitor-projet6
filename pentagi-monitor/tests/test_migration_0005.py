"""Migration 0005 (M4) appliquée à une base v4 AVEC données : rien n'est perdu."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from database.connection import Database
from database.errors import MigrationPrecheckError
from database.migrator import MigrationRunner
from tests.helpers import (
    TS,
    file_sha256,
    insert_evidence,
    make_settings,
    pragma_value,
    seed_dataset,
    table_columns,
    table_rows,
)


def _v4_database(tmp_path: Path, migrations_copy: Path, seed) -> tuple[Database, Path]:
    parked = tmp_path / "parked"
    parked.mkdir()
    later = [p for p in migrations_copy.iterdir() if int(p.name[:4]) >= 5]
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


def test_v4_evidence_data_is_preserved(tmp_path, migrations_copy):
    db, path = _v4_database(tmp_path, migrations_copy, seed_dataset)
    columns = table_columns(path)
    before = table_rows(path, columns)
    report = db.initialize(allow_upgrade=True)
    assert report.applied == [m.label for m in MigrationRunner(db).migrations[4:]]
    assert report.applied[0] == "0005_evidence_management"
    assert report.backup is not None and report.backup.integrity == "ok"
    assert table_rows(path, columns) == before
    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute("SELECT DISTINCT reference, original_name, file_size, tool FROM evidences"
                            ).fetchall() == [(None, None, None, None)]
        assert conn.execute("SELECT COUNT(*) FROM custody_events").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # Les liens constat -> preuve existants restent valides.
        assert conn.execute("SELECT COUNT(*) FROM findings WHERE evidence_id IS NOT NULL").fetchone()[0] == 2
    finally:
        conn.close()


def test_duplicate_evidence_content_blocks_0005_without_modification(tmp_path, migrations_copy):
    def seed(conn):
        ids = seed_dataset(conn)
        insert_evidence(conn, ids["i1"])  # même SHA-256 que la preuve existante de i1

    db, path = _v4_database(tmp_path, migrations_copy, seed)
    digest = file_sha256(path)
    with pytest.raises(MigrationPrecheckError, match="doublon de preuve"):
        db.initialize(allow_upgrade=True)
    assert file_sha256(path) == digest
    assert pragma_value(path, "user_version") == 4
