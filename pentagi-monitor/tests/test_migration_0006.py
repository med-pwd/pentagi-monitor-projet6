"""Migration 0006 (M5) appliquée à une base v5 AVEC décisions : rien n'est perdu."""
from __future__ import annotations

import sqlite3

from database.connection import Database
from database.migrator import MigrationRunner
from services.approval_service import ApprovalService
from tests.helpers import make_settings, seed_dataset, table_columns, table_rows


def test_v5_approvals_are_preserved_and_become_append_only(tmp_path, migrations_copy):
    parked = tmp_path / "parked"
    parked.mkdir()
    later = [p for p in migrations_copy.iterdir() if int(p.name[:4]) >= 6]
    for path in later:
        path.rename(parked / path.name)
    settings = make_settings(tmp_path, migrations_dir=migrations_copy)
    v5 = Database(settings)
    runner = MigrationRunner(v5)
    conn = v5.open_connection()
    try:
        assert runner._create_fresh(conn, runner.migrations) is True
    finally:
        conn.close()
    ids: dict[str, str] = {}
    with v5.transaction() as conn:
        ids.update(seed_dataset(conn))
        conn.execute("UPDATE approvals SET reason = 'modifiable en v5'")  # encore permis avant 0006
    columns = table_columns(settings.db_path)
    before = table_rows(settings.db_path, columns)

    for path in later:
        (parked / path.name).rename(path)
    db = Database(settings)
    report = db.initialize(allow_upgrade=True)

    assert report.applied == ["0006_approval_tracking"]
    assert table_rows(settings.db_path, columns) == before
    raw = sqlite3.connect(str(settings.db_path))
    try:
        assert raw.execute("SELECT DISTINCT supersedes_id, correction_reason FROM approvals").fetchall() == [(None, None)]
        assert raw.execute("PRAGMA foreign_key_check").fetchall() == []
        try:
            raw.execute("UPDATE approvals SET reason = 'x'")
            raise AssertionError("UPDATE aurait dû être refusé")
        except sqlite3.IntegrityError as exc:
            assert "append-only" in str(exc)
    finally:
        raw.close()
    # Les décisions existantes sont en vigueur et peuvent être corrigées.
    service = ApprovalService(db)
    assert len(service.effective(ids["i1"])) == 2
    old = service.approvals.get_by_id(ids["a1"])
    new = service.correct(old.id, corrected_by="m3", correction_reason="reprise après migration",
                          reason="motif précisé")
    assert [a.id for a in service.history(new.id)] == [old.id, new.id]
