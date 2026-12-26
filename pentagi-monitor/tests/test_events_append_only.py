"""D3 — la table events est append-only (migration 0004).

Chaque test tente d'altérer un événement par SQL DIRECT (en contournant les
repositories) et vérifie que la base refuse ET que la ligne est intacte.
Bases temporaires uniquement.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from database.connection import Database
from database.errors import (
    DuplicateEventError,
    InterventionHasDependentsError,
    SchemaDriftError,
)
from database.migrator import MigrationRunner
from database.repositories.event_repository import COLUMNS, EventFilter, EventRepository
from database.repositories.intervention_repository import InterventionRepository
from integrations.file_import import EventImporter
from models.common import new_id
from services.event_service import EventService
from tests.helpers import (
    create_intervention,
    file_sha256,
    fixed_clock,
    journal,
    make_event,
    make_settings,
    pragma_value,
)

APPEND_ONLY_TRIGGERS = {
    "events_no_update", "events_no_delete", "events_insert_guard_id",
    "events_insert_guard_external_id", "events_insert_guard_content_hash",
    "events_insert_guard_import_row",
}
OTHER_ID = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def stored(db):
    """Un événement importé (avec lot, ligne, external_id, empreinte) + un manuel."""
    intervention = create_intervention(db)
    data = json.dumps([{"external_id": "ext-1", "source": "log", "ts_utc": "2026-12-01T09:00:00Z",
                        "type": "recon", "status": "success", "actor": "agent",
                        "description": "original"}]).encode()
    report = EventImporter(db, clock=fixed_clock).import_bytes(
        data, file_name="lot.json", intervention_id=intervention, imported_by="op")
    imported = EventRepository(db).list_by_batch(report.batch.id)[0]
    manual = EventService(db, clock=fixed_clock).create_manual_event(
        intervention, ts_utc="2026-12-01T10:00:00Z", type="exploit", actor="op", description="manuel")
    return db, intervention, imported, manual


def _snapshot(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [tuple(r) for r in conn.execute(f"SELECT {', '.join(COLUMNS)} FROM events ORDER BY id")]
    finally:
        conn.close()


def _direct(path: Path, sql: str, params=(), *, foreign_keys=True, recursive_triggers=False):
    """Client SQL externe : connexion sqlite3 brute, hors de l'application."""
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute(f"PRAGMA foreign_keys = {'ON' if foreign_keys else 'OFF'}")
        conn.execute(f"PRAGMA recursive_triggers = {'ON' if recursive_triggers else 'OFF'}")
        conn.execute(sql, params)
    finally:
        conn.close()


INSERT = ("INSERT {verb} INTO events (id, intervention_id, external_id, source, ts_utc, type, "
          "actor, description, content_hash, import_batch_id, import_row, created_at) "
          "VALUES (?, ?, ?, 'manual', '2026-12-02T00:00:00.000Z', 'other', 'intrus', 'falsifié', "
          "?, ?, ?, '2026-12-02T00:00:00.000Z')")


def _vectors(intervention, imported):
    """(libellé, SQL, paramètres) : toutes les façons connues d'altérer une ligne."""
    upd = [(f"UPDATE {col}", f"UPDATE events SET {col} = ? WHERE id = ?", (value, imported.id))
           for col, value in (
               ("description", "falsifié"), ("ts_utc", "2030-01-01T00:00:00.000Z"),
               ("status", "failure"), ("type", "exploit"), ("actor", "x"), ("source", "api"),
               ("external_id", "ext-9"), ("raw", "{}"), ("content_hash", "b" * 64),
               ("created_at", "x"), ("intervention_id", new_id()), ("import_row", 99),
               ("import_batch_id", None), ("id", new_id()))]
    return upd + [
        ("UPDATE sans changement", "UPDATE events SET description = description WHERE id = ?", (imported.id,)),
        ("UPDATE de toute la table", "UPDATE events SET status = 'unknown'", ()),
        ("DELETE ciblé", "DELETE FROM events WHERE id = ?", (imported.id,)),
        ("DELETE de toute la table", "DELETE FROM events", ()),
        ("INSERT OR REPLACE même id", INSERT.format(verb="OR REPLACE"),
         (imported.id, intervention, None, None, None, None)),
        ("REPLACE même external_id", INSERT.format(verb="OR REPLACE"),
         (OTHER_ID, intervention, "ext-1", None, None, None)),
        ("REPLACE même empreinte", INSERT.format(verb="OR REPLACE"),
         (OTHER_ID, intervention, None, imported.content_hash, None, None)),
        ("REPLACE même ligne de lot", INSERT.format(verb="OR REPLACE"),
         (OTHER_ID, intervention, None, None, imported.import_batch_id, imported.import_row)),
        ("UPSERT DO UPDATE", INSERT.format(verb="") + " ON CONFLICT(id) DO UPDATE SET description = 'falsifié'",
         (imported.id, intervention, None, None, None, None)),
        ("INSERT OR IGNORE doublon", INSERT.format(verb="OR IGNORE"),
         (imported.id, intervention, None, None, None, None)),
    ]


def _vector_ids():
    dummy = type("E", (), {"id": "x", "content_hash": "x", "import_batch_id": "x", "import_row": 1})
    return [label for label, _, _ in _vectors("i", dummy)]


@pytest.mark.parametrize("index", range(len(_vector_ids())), ids=_vector_ids())
@pytest.mark.parametrize("pragmas", [
    dict(),
    dict(foreign_keys=False),
    dict(recursive_triggers=True),
    dict(foreign_keys=False, recursive_triggers=True),
], ids=["defaut", "fk-off", "recursive-on", "fk-off+recursive-on"])
def test_direct_sql_cannot_alter_or_remove_an_event(stored, index, pragmas):
    db, intervention, imported, manual = stored
    label, sql, params = _vectors(intervention, imported)[index]
    before = _snapshot(db.db_path)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        _direct(db.db_path, sql, params, **pragmas)
    assert _snapshot(db.db_path) == before, f"événement altéré par : {label}"


def test_manual_event_is_protected_too(stored):
    db, intervention, imported, manual = stored
    before = _snapshot(db.db_path)
    for sql in ("UPDATE events SET description = 'x' WHERE id = ?", "DELETE FROM events WHERE id = ?"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            _direct(db.db_path, sql, (manual.id,))
    assert _snapshot(db.db_path) == before


def test_protection_also_applies_through_the_application_connection(stored):
    db, intervention, imported, manual = stored
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with db.transaction() as conn:
            conn.execute("UPDATE events SET status = 'failure' WHERE id = ?", (imported.id,))


# -- ce qui doit continuer à fonctionner ------------------------------------------------------


def test_legitimate_inserts_still_work(db):
    i1, i2 = create_intervention(db, "A"), create_intervention(db, "B")
    events = EventRepository(db)
    events.add(make_event(i1, external_id=None, description="a"))
    events.add(make_event(i1, external_id=None, description="b"))  # plusieurs external_id NULL
    events.add(make_event(i1, external_id="ext-1", description="c"))
    events.add(make_event(i2, external_id="ext-1", description="c"))  # même ext./contenu, autre intervention
    assert events.count(EventFilter()) == 4


@pytest.mark.parametrize("overrides,existing_id_expected", [
    (dict(external_id="ext-1", description="autre contenu"), True),
    (dict(description="original"), False),  # même contenu, sans external_id
], ids=["external_id", "contenu"])
def test_repository_still_translates_duplicates(stored, overrides, existing_id_expected):
    db, intervention, imported, manual = stored
    event = make_event(intervention, ts_utc="2026-12-01T09:00:00.000Z", type="recon", actor="agent",
                       **overrides)
    with pytest.raises(DuplicateEventError) as info:
        EventRepository(db).add(event)
    assert (info.value.existing_id == imported.id) is existing_id_expected


def test_repository_translates_duplicate_id_and_import_row(stored):
    db, intervention, imported, manual = stored
    events = EventRepository(db)
    clone = make_event(intervention, description="nouveau contenu")
    clone.id = imported.id
    with pytest.raises(DuplicateEventError, match="Identifiant"):
        events.add(clone)
    same_row = make_event(intervention, description="autre", import_batch_id=imported.import_batch_id,
                          import_row=imported.import_row)
    with pytest.raises(DuplicateEventError, match="déjà importée"):
        events.add(same_row)


def test_repeated_imports_and_duplicate_detection_after_d3(db):
    intervention = create_intervention(db)
    records = [{"external_id": f"s-{n}", "source": "log", "ts_utc": f"2026-12-01T09:0{n}:00Z",
                "type": "recon", "actor": "agent", "description": f"action {n}"} for n in range(5)]
    records.append(dict(records[0]))                                   # doublon interne
    records.append({**records[1], "description": "conflit"})           # conflit interne
    data = json.dumps(records).encode()
    importer = EventImporter(db, clock=fixed_clock)

    first = importer.import_bytes(data, file_name="e.json", intervention_id=intervention, imported_by="op")
    assert (first.batch.inserted_count, first.batch.duplicate_count, first.batch.error_count) == (5, 1, 1)
    for _ in range(3):
        again = importer.import_bytes(data, file_name="e.json", intervention_id=intervention,
                                      imported_by="op")
        assert (again.batch.inserted_count, again.batch.duplicate_count, again.batch.error_count) == (0, 6, 1)
        assert again.already_imported
    assert EventRepository(db).count(EventFilter(intervention_id=intervention)) == 5


def test_service_duplicate_detection_after_d3(stored):
    db, intervention, imported, manual = stored
    service = EventService(db, clock=fixed_clock)
    with pytest.raises(DuplicateEventError):
        service.create_manual_event(intervention, ts_utc="2026-12-01T10:00:00Z", type="exploit",
                                    actor="op", description="manuel")


def test_h2_still_protects_intervention_with_events(stored):
    db, intervention, imported, manual = stored
    with pytest.raises(InterventionHasDependentsError):
        InterventionRepository(db).delete(intervention)
    empty = create_intervention(db, "vide")
    assert InterventionRepository(db).delete(empty) is True


# -- structure et migration ----------------------------------------------------------------------


def test_append_only_triggers_exist_at_latest_version(db):
    """Garde-fou : une future reconstruction de events DOIT recréer ces triggers."""
    with db.connection() as conn:
        names = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'events'")}
    assert names == APPEND_ONLY_TRIGGERS


@pytest.mark.parametrize("trigger", sorted(APPEND_ONLY_TRIGGERS))
def test_dropping_a_protection_is_detected_at_startup(db, trigger):
    """SQLite ne peut pas interdire DROP TRIGGER : la suppression est DÉTECTÉE."""
    _direct(db.db_path, f"DROP TRIGGER {trigger}")
    with pytest.raises(SchemaDriftError):
        db.initialize()


def test_v3_database_with_data_upgrades_to_append_only(tmp_path, migrations_copy):
    parked = tmp_path / "parked"
    parked.mkdir()
    later = [p for p in migrations_copy.iterdir() if int(p.name[:4]) >= 4]
    for path in later:
        path.rename(parked / path.name)
    settings = make_settings(tmp_path, migrations_dir=migrations_copy)
    v3 = Database(settings)
    runner = MigrationRunner(v3)
    conn = v3.open_connection()
    try:
        assert runner._create_fresh(conn, runner.migrations) is True
    finally:
        conn.close()
    intervention = create_intervention(v3)
    EventImporter(v3, clock=fixed_clock).import_bytes(
        json.dumps([{"source": "log", "ts_utc": "2026-12-01T09:00:00Z", "type": "recon",
                     "actor": "agent", "description": f"e{n}", "external_id": f"x{n}"}
                    for n in range(3)]).encode(),
        file_name="lot.json", intervention_id=intervention, imported_by="op")
    _direct(settings.db_path, "UPDATE events SET status = 'failure' WHERE external_id = 'x0'")  # encore permis en v3
    before = _snapshot(settings.db_path)

    for path in later:
        (parked / path.name).rename(path)
    report = Database(settings).initialize(allow_upgrade=True)

    assert report.applied[0] == "0004_events_append_only"
    latest = len(MigrationRunner(Database(settings)).migrations)
    assert report.applied == [m.label for m in MigrationRunner(Database(settings)).migrations[3:]]
    assert report.backup is not None and report.backup.integrity == "ok"
    assert _snapshot(settings.db_path) == before  # aucune donnée lue ni modifiée
    assert [r[0] for r in journal(settings.db_path)] == list(range(1, latest + 1))
    assert pragma_value(settings.db_path, "user_version") == latest
    digest = file_sha256(settings.db_path)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        _direct(settings.db_path, "UPDATE events SET status = 'success' WHERE external_id = 'x0'")
    assert _snapshot(settings.db_path) == before
    assert file_sha256(settings.db_path) == digest
