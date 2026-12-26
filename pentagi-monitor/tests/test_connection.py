"""Tests de la couche de connexion : schéma, mode WAL, clés étrangères, RESTRICT."""
from __future__ import annotations

import sqlite3

import pytest

EXPECTED_TABLES = {
    "interventions", "events", "approvals", "evidences",
    "findings", "evaluations", "report_corrections",
}


def test_initialize_creates_the_seven_tables(db):
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    names = {row["name"] for row in rows}
    assert EXPECTED_TABLES.issubset(names)


def test_wal_mode_enabled(db):
    with db.connection() as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert str(mode).lower() == "wal"


def test_foreign_keys_enabled(db):
    with db.connection() as conn:
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
    assert fk == 1


def test_foreign_key_restrict_blocks_deleting_parent_with_children(db):
    """Remplace l'ancien test de cascade : depuis la migration 0002 (audit H2),
    supprimer une intervention qui a des enfants est REFUSÉ et rien n'est effacé."""
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO interventions "
            "(id, title, target_ip, operator, agent, llm, status, created_at, updated_at) "
            "VALUES ('i1', 't', '10.0.0.1', 'op', 'PentAGI', 'Gemini', 'planned', "
            "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO events "
            "(id, intervention_id, source, ts_utc, type, actor, description, created_at) "
            "VALUES ('e1', 'i1', 'manual', '2026-01-01T00:00:01Z', 'recon', 'agent', "
            "'nmap', '2026-01-01T00:00:01Z')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction() as conn:
            conn.execute("DELETE FROM interventions WHERE id = 'i1'")
    with db.connection() as conn:
        remaining = conn.execute(
            "SELECT COUNT(*) FROM events WHERE intervention_id = 'i1'"
        ).fetchone()[0]
        parent = conn.execute("SELECT COUNT(*) FROM interventions WHERE id = 'i1'").fetchone()[0]
    assert remaining == 1
    assert parent == 1


def test_settings_are_isolated_from_real_database(tmp_path):
    """La garde autouse redirige get_settings() hors de data/monitor.db."""
    from core.config import PROJECT_ROOT, get_settings

    settings = get_settings()
    assert tmp_path in settings.db_path.parents
    assert settings.db_path != PROJECT_ROOT / "data" / "monitor.db"
