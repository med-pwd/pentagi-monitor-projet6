"""Contraintes d'intégrité en base après migration (audit H1, H2, H3).

Ces tests passent par du SQL brut pour prouver que la BASE elle-même protège
les données, indépendamment des modèles Python.
"""
from __future__ import annotations

import sqlite3

import pytest

from tests.helpers import (
    CHILD_INSERTERS,
    TABLES,
    insert_approval,
    insert_evaluation,
    insert_event,
    insert_evidence,
    insert_finding,
    insert_intervention,
    insert_row_with_id,
)

# -- H1 : identifiants obligatoires --------------------------------------------------


@pytest.mark.parametrize("table", TABLES)
def test_null_id_rejected(db, table):
    with pytest.raises(sqlite3.IntegrityError, match="NOT NULL"):
        with db.transaction() as conn:
            insert_row_with_id(conn, table, None)


@pytest.mark.parametrize("blank", ["", "   "], ids=["vide", "espaces"])
@pytest.mark.parametrize("table", TABLES)
def test_blank_id_rejected(db, table, blank):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        with db.transaction() as conn:
            insert_row_with_id(conn, table, blank)


@pytest.mark.parametrize("table", TABLES)
def test_schema_primary_key_is_not_null(db, table):
    with db.connection() as conn:
        columns = {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}
    assert columns["id"]["pk"] == 1
    assert columns["id"]["notnull"] == 1


# -- H2 : aucune cascade, preuves protégées -----------------------------------------


@pytest.mark.parametrize("child_table", list(CHILD_INSERTERS))
def test_delete_intervention_with_child_is_restricted(db, child_table):
    with db.transaction() as conn:
        parent = insert_intervention(conn)
        child = CHILD_INSERTERS[child_table](conn, parent)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with db.transaction() as conn:
            conn.execute("DELETE FROM interventions WHERE id = ?", (parent,))
    with db.connection() as conn:
        assert conn.execute("SELECT 1 FROM interventions WHERE id = ?", (parent,)).fetchone()
        assert conn.execute(f"SELECT 1 FROM {child_table} WHERE id = ?", (child,)).fetchone()


def test_delete_intervention_without_children_is_allowed(db):
    with db.transaction() as conn:
        parent = insert_intervention(conn)
    with db.transaction() as conn:
        assert conn.execute("DELETE FROM interventions WHERE id = ?", (parent,)).rowcount == 1


def test_evidence_delete_is_forbidden(db):
    with db.transaction() as conn:
        evidence = insert_evidence(conn, insert_intervention(conn))
    with pytest.raises(sqlite3.IntegrityError, match="suppression interdite"):
        with db.transaction() as conn:
            conn.execute("DELETE FROM evidences WHERE id = ?", (evidence,))
    with db.connection() as conn:
        assert conn.execute("SELECT 1 FROM evidences WHERE id = ?", (evidence,)).fetchone()


IMMUTABLE_EVIDENCE_COLUMNS = {
    "sha256": "b" * 64,
    "file_path": "evidence/autre.pcap",
    "source_ref": "autre",
    "collected_at": "2030-01-01T00:00:00Z",
    "collected_by": "quelqu'un d'autre",
    "description": "réécrite",
    "mime": "text/plain",
    "created_at": "2030-01-01T00:00:00Z",
    "id": "nouvel-id",
}


@pytest.mark.parametrize("column", list(IMMUTABLE_EVIDENCE_COLUMNS))
def test_evidence_provenance_is_immutable(db, column):
    with db.transaction() as conn:
        evidence = insert_evidence(conn, insert_intervention(conn))
    with pytest.raises(sqlite3.IntegrityError, match="immuables"):
        with db.transaction() as conn:
            conn.execute(
                f"UPDATE evidences SET {column} = ? WHERE id = ?",
                (IMMUTABLE_EVIDENCE_COLUMNS[column], evidence),
            )


def test_evidence_intervention_is_immutable(db):
    with db.transaction() as conn:
        evidence = insert_evidence(conn, insert_intervention(conn))
        other = insert_intervention(conn)
    with pytest.raises(sqlite3.IntegrityError, match="immuables"):
        with db.transaction() as conn:
            conn.execute("UPDATE evidences SET intervention_id = ? WHERE id = ?", (other, evidence))


def test_evidence_verified_flag_can_be_updated(db):
    with db.transaction() as conn:
        evidence = insert_evidence(conn, insert_intervention(conn))
    with db.transaction() as conn:
        conn.execute("UPDATE evidences SET verified = 1 WHERE id = ?", (evidence,))
    with db.connection() as conn:
        assert conn.execute("SELECT verified FROM evidences WHERE id = ?", (evidence,)).fetchone()[0] == 1


APPEND_ONLY_TABLES = {"events", "approvals"}  # D3 : migrations 0004 et 0006


def _drop_append_only_triggers(db, table: str = "events") -> None:
    """Simulation (base TEMPORAIRE) : retire les triggers D3 pour prouver que la
    clé étrangère H2/H3 reste une seconde barrière indépendante."""
    with db.transaction() as conn:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?", (table,))]
        assert names, "triggers D3 attendus"
        for name in names:
            conn.execute(f'DROP TRIGGER "{name}"')


@pytest.mark.parametrize("child", ["approvals", "evaluations"])
def test_delete_referenced_event_is_restricted(db, child):
    with db.transaction() as conn:
        parent = insert_intervention(conn)
        event = insert_event(conn, parent)
        CHILD_INSERTERS[child](conn, parent, event_id=event)
    # 1re barrière : events est append-only (D3).
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with db.transaction() as conn:
            conn.execute("DELETE FROM events WHERE id = ?", (event,))
    # 2e barrière : sans les triggers, la clé étrangère RESTRICT (H2) refuse encore.
    _drop_append_only_triggers(db)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with db.transaction() as conn:
            conn.execute("DELETE FROM events WHERE id = ?", (event,))


def test_no_cascade_or_set_null_anywhere(db):
    with db.connection() as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )]
        actions = {
            (t, r["from"]): r["on_delete"]
            for t in tables
            for r in conn.execute(f"PRAGMA foreign_key_list({t})")
        }
    assert actions, "aucune clé étrangère trouvée"
    assert set(actions.values()) == {"RESTRICT"}, actions


def test_evidence_triggers_exist(db):
    with db.connection() as conn:
        triggers = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert {"evidences_no_delete", "evidences_immutable_provenance"} <= triggers


# -- H3 : pas de référence vers une autre intervention -------------------------------

CROSS_REFERENCES = {
    "approvals": (insert_event, lambda c, i, ref: insert_approval(c, i, event_id=ref)),
    "evaluations": (insert_event, lambda c, i, ref: insert_evaluation(c, i, event_id=ref)),
    "findings": (insert_evidence, lambda c, i, ref: insert_finding(c, i, evidence_id=ref)),
}


@pytest.mark.parametrize("child", list(CROSS_REFERENCES))
def test_cross_intervention_reference_rejected(db, child):
    make_parent_ref, make_child = CROSS_REFERENCES[child]
    with db.transaction() as conn:
        i1, i2 = insert_intervention(conn), insert_intervention(conn)
        ref = make_parent_ref(conn, i1)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with db.transaction() as conn:
            make_child(conn, i2, ref)


@pytest.mark.parametrize("child", list(CROSS_REFERENCES))
def test_same_intervention_reference_accepted(db, child):
    make_parent_ref, make_child = CROSS_REFERENCES[child]
    with db.transaction() as conn:
        i1 = insert_intervention(conn)
        make_child(conn, i1, make_parent_ref(conn, i1))


@pytest.mark.parametrize("child", list(CROSS_REFERENCES))
def test_null_reference_accepted(db, child):
    _, make_child = CROSS_REFERENCES[child]
    with db.transaction() as conn:
        make_child(conn, insert_intervention(conn), None)


@pytest.mark.parametrize("child", list(CROSS_REFERENCES))
def test_reference_to_missing_row_rejected(db, child):
    _, make_child = CROSS_REFERENCES[child]
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with db.transaction() as conn:
            make_child(conn, insert_intervention(conn), "inexistant")


@pytest.mark.parametrize("child", list(CROSS_REFERENCES))
def test_moving_child_to_other_intervention_rejected(db, child):
    make_parent_ref, make_child = CROSS_REFERENCES[child]
    with db.transaction() as conn:
        i1, i2 = insert_intervention(conn), insert_intervention(conn)
        row = make_child(conn, i1, make_parent_ref(conn, i1))
    if child in APPEND_ONLY_TABLES:
        # 1re barrière : table append-only (D3) ; puis, triggers retirés, la clé étrangère.
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            with db.transaction() as conn:
                conn.execute(f"UPDATE {child} SET intervention_id = ? WHERE id = ?", (i2, row))
        _drop_append_only_triggers(db, child)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with db.transaction() as conn:
            conn.execute(f"UPDATE {child} SET intervention_id = ? WHERE id = ?", (i2, row))


def test_moving_referenced_event_rejected(db):
    with db.transaction() as conn:
        i1, i2 = insert_intervention(conn), insert_intervention(conn)
        event = insert_event(conn, i1)
        insert_approval(conn, i1, event_id=event)
    # 1re barrière : events est append-only (D3).
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with db.transaction() as conn:
            conn.execute("UPDATE events SET intervention_id = ? WHERE id = ?", (i2, event))
    # 2e barrière : sans les triggers, la clé étrangère composite (H3) refuse encore.
    _drop_append_only_triggers(db)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with db.transaction() as conn:
            conn.execute("UPDATE events SET intervention_id = ? WHERE id = ?", (i2, event))


EXPECTED_COMPOSITE_FKS = {
    "approvals": ("events", ["event_id", "intervention_id"], ["id", "intervention_id"]),
    "evaluations": ("events", ["event_id", "intervention_id"], ["id", "intervention_id"]),
    "findings": ("evidences", ["evidence_id", "intervention_id"], ["id", "intervention_id"]),
}


@pytest.mark.parametrize("child", list(EXPECTED_COMPOSITE_FKS))
def test_composite_foreign_key_structure(db, child):
    parent, from_cols, to_cols = EXPECTED_COMPOSITE_FKS[child]
    with db.connection() as conn:
        rows = [r for r in conn.execute(f"PRAGMA foreign_key_list({child})") if r["table"] == parent]
    assert [r["from"] for r in sorted(rows, key=lambda r: r["seq"])] == from_cols
    assert [r["to"] for r in sorted(rows, key=lambda r: r["seq"])] == to_cols
    assert {r["on_delete"] for r in rows} == {"RESTRICT"}
