"""Import d'événements (M2) : JSON / CSV, idempotence, doublons, erreurs, traçabilité.

Toutes les données sont FICTIVES et construites dans les tests.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

import pytest

import integrations.file_import as file_import
from database.errors import InterventionHasDependentsError, InterventionNotFoundError
from database.repositories.event_repository import EventFilter, EventRepository
from database.repositories.intervention_repository import InterventionRepository
from integrations.file_import import EventImporter, ImportFileError
from models.common import new_id
from services.event_service import EventService
from tests.helpers import PROJECT_ROOT, create_intervention, fixed_clock

EXAMPLES = PROJECT_ROOT / "docs" / "examples"


def _events_json(*records) -> bytes:
    return json.dumps(list(records), ensure_ascii=False).encode("utf-8")


def _rec(n: int, **overrides) -> dict:
    record = {"external_id": f"step-{n}", "source": "log", "ts_utc": f"2026-12-01T09:{n:02d}:00Z",
              "type": "recon", "actor": "agent", "description": f"action fictive {n}"}
    record.update(overrides)
    return record


@pytest.fixture
def importer(db):
    return EventImporter(db, clock=fixed_clock)


@pytest.fixture
def intervention(db):
    return create_intervention(db)


@pytest.fixture
def events(db):
    return EventRepository(db)


def _import(importer, intervention, data: bytes, name="evenements.json", **kwargs):
    return importer.import_bytes(data, file_name=name, intervention_id=intervention,
                                 imported_by="operateur", **kwargs)


# -- cas nominal et traçabilité ---------------------------------------------------------------


def test_json_import_inserts_events_with_full_provenance(importer, intervention, events):
    data = _events_json(_rec(1, champ_libre="gardé"), _rec(2, status="échec"), _rec(3, external_id=None))
    report = _import(importer, intervention, data)

    batch = report.batch
    assert (batch.status, batch.total_rows, batch.inserted_count) == ("completed", 3, 3)
    assert (batch.duplicate_count, batch.error_count, batch.errors) == (0, 0, None)
    assert batch.file_name == "evenements.json" and batch.format == "json"
    assert batch.file_size == len(data) and len(batch.file_sha256) == 64
    assert batch.imported_by == "operateur" and not report.already_imported

    stored = events.list_by_batch(batch.id)
    assert [e.import_row for e in stored] == [1, 2, 3]
    assert {e.origin for e in stored} == {"import"}
    assert stored[1].status == "failure" and stored[0].source == "log"
    assert stored[2].external_id is None
    assert json.loads(stored[0].raw) == _rec(1, champ_libre="gardé")  # ligne d'origine complète
    assert [r.outcome for r in report.rows] == ["inserted"] * 3


def test_reimporting_the_same_file_is_idempotent(importer, intervention, events, db):
    data = _events_json(_rec(1), _rec(2), _rec(3, external_id=None))
    first = _import(importer, intervention, data)
    second = _import(importer, intervention, data)

    assert second.batch.status == "completed"
    assert (second.batch.inserted_count, second.batch.duplicate_count) == (0, 3)
    assert second.already_imported and second.previous_imports[0].id == first.batch.id
    assert events.count(EventFilter(intervention_id=intervention)) == 3
    assert len(EventService(db).batches.list(intervention)) == 2  # chaque tentative est tracée
    assert {r.outcome for r in second.rows} == {"duplicate"}


def test_csv_import_with_semicolon_and_bom(importer, intervention, events):
    content = ("\ufeffexternal_id;source;ts_utc;type;status;actor;description;colonne_libre\n"
               "c-1;log;2026-12-01T10:00:00+01:00;exploit;partiel;agent;exploit fictif;x\n"
               ";manual;2026-12-01T09:30:00Z;approval;;human;refus fictif;\n")
    report = _import(importer, intervention, content.encode("utf-8"), name="journal.csv")
    assert (report.batch.format, report.batch.inserted_count) == ("csv", 2)
    stored = events.list_by_batch(report.batch.id)
    assert [(e.ts_utc, e.status, e.external_id) for e in stored] == [
        ("2026-12-01T09:00:00.000Z", "partial", "c-1"),
        ("2026-12-01T09:30:00.000Z", "unknown", None),
    ]
    assert json.loads(stored[0].raw)["colonne_libre"] == "x"


def test_same_events_from_json_then_csv_are_deduplicated(importer, intervention, events):
    _import(importer, intervention, _events_json(_rec(1), _rec(2, external_id=None)))
    csv_content = ("external_id,source,ts_utc,type,actor,description\n"
                   "step-1,manual,2026-12-01T10:01:00+01:00,recon,agent,action fictive 1\n"
                   ",api,2026-12-01T09:02:00Z,recon,agent,action fictive 2\n")
    report = _import(importer, intervention, csv_content.encode(), name="export.csv")
    assert (report.batch.inserted_count, report.batch.duplicate_count) == (0, 2)
    assert events.count(EventFilter(intervention_id=intervention)) == 2


def test_documented_fictitious_examples_import_cleanly(importer, intervention, events):
    report_json = importer.import_file(EXAMPLES / "evenements_exemple_FICTIF.json",
                                       intervention_id=intervention, imported_by="doc")
    assert (report_json.batch.status, report_json.batch.inserted_count) == ("completed", 3)
    report_csv = importer.import_file(EXAMPLES / "evenements_exemple_FICTIF.csv",
                                      intervention_id=intervention, imported_by="doc")
    assert (report_csv.batch.inserted_count, report_csv.batch.duplicate_count) == (1, 1)
    statuses = {e.external_id: e.status for e in events.list_by_intervention(intervention)}
    assert statuses["exemple-fictif-1"] == "success" and statuses["exemple-fictif-2"] == "blocked"


# -- lignes invalides, doublons et conflits -------------------------------------------------------


def test_invalid_rows_are_reported_and_valid_rows_imported(importer, intervention, events):
    data = _events_json(
        _rec(1),
        _rec(2, ts_utc="2026-12-01T09:02:00"),        # sans fuseau
        _rec(3, type="hack"),
        _rec(4, actor=""),
        "pas un objet",
        _rec(6, ts_utc="2030-01-01T00:00:00Z"),       # futur
    )
    report = _import(importer, intervention, data)
    batch = report.batch
    assert (batch.status, batch.inserted_count, batch.error_count) == ("completed_with_errors", 1, 5)
    errors = batch.error_list
    assert {(e["row"], e["field"]) for e in errors} == {
        (2, "ts_utc"), (3, "type"), (4, "actor"), (5, "(ligne)"), (6, "ts_utc")}
    assert events.count(EventFilter(intervention_id=intervention)) == 1


def test_file_with_only_invalid_rows_is_failed(importer, intervention, events):
    report = _import(importer, intervention, _events_json(_rec(1, type="x"), _rec(2, source="?")))
    assert (report.batch.status, report.batch.inserted_count, report.batch.error_count) == ("failed", 0, 2)
    assert events.count(EventFilter()) == 0


def test_duplicates_inside_the_same_file(importer, intervention, events):
    data = _events_json(_rec(1), _rec(1), _rec(2, external_id=None), _rec(2, external_id=None))
    report = _import(importer, intervention, data)
    assert [r.outcome for r in report.rows] == ["inserted", "duplicate", "inserted", "duplicate"]
    assert "ligne 1" in report.rows[1].message
    assert events.count(EventFilter()) == 2


def test_external_id_conflict_inside_file_is_an_error(importer, intervention, events):
    report = _import(importer, intervention, _events_json(_rec(1), _rec(1, description="différent")))
    assert [r.outcome for r in report.rows] == ["inserted", "error"]
    assert report.batch.error_list[0]["field"] == "external_id"


def test_external_id_conflict_with_existing_event_never_overwrites(importer, intervention, events):
    _import(importer, intervention, _events_json(_rec(1)))
    report = _import(importer, intervention, _events_json(_rec(1, description="réécriture tentée")))
    assert report.batch.status == "failed" and report.rows[0].outcome == "error"
    assert "contenu différent" in report.batch.error_list[0]["message"]
    assert events.list_by_intervention(intervention)[0].description == "action fictive 1"


def test_row_targeting_another_intervention_is_rejected(db, importer, intervention, events):
    other = create_intervention(db, "autre")
    data = _events_json(_rec(1, intervention_id=other), _rec(2, intervention_id=intervention),
                        _rec(3, intervention_id="int-2026-001"))
    report = _import(importer, intervention, data)
    assert [r.outcome for r in report.rows] == ["error", "inserted", "error"]
    assert events.count(EventFilter(intervention_id=other)) == 0


# -- erreurs au niveau du fichier ------------------------------------------------------------------


@pytest.mark.parametrize("data,name,fragment", [
    (b"{pas du json", "e.json", "JSON invalide"),
    (b'{"events": []}', "e.json", "TABLEAU"),
    (b"[]", "e.json", "aucun événement"),
    (b"\xff\xfe\x00\x00", "e.json", "UTF-8"),
    (b"external_id,ts_utc\nx,2026-12-01T09:00:00Z\n", "e.csv", "obligatoires absentes"),
    (b"source,source,ts_utc,type,actor,description\n", "e.csv", "double"),
    (b"", "e.csv", "aucun événement"),
    (b"[" * 100_000 + b"]" * 100_000, "e.json", "JSON"),
], ids=["json-invalide", "json-objet", "json-vide", "encodage", "csv-colonnes", "csv-doublon",
        "csv-vide", "json-imbrique"])  # ids courts : chemins tmp_path valides sous Windows
def test_unreadable_file_creates_a_failed_batch_without_events(importer, intervention, events,
                                                               data, name, fragment):
    report = _import(importer, intervention, data, name=name)
    batch = report.batch
    assert (batch.status, batch.total_rows, batch.inserted_count) == ("failed", 0, 0)
    assert fragment in batch.error_list[0]["message"]
    assert events.count(EventFilter()) == 0


def test_too_many_values_in_a_csv_row_is_a_row_error(importer, intervention):
    content = ("source,ts_utc,type,actor,description\n"
               "log,2026-12-01T09:00:00Z,recon,agent,ok\n"
               "log,2026-12-01T09:01:00Z,recon,agent,trop,de,valeurs\n")
    report = _import(importer, intervention, content.encode(), name="e.csv")
    assert [r.outcome for r in report.rows] == ["inserted", "error"]


def test_unsupported_format_raises_without_batch(db, importer, intervention):
    with pytest.raises(ImportFileError):
        _import(importer, intervention, b"x", name="evenements.xml")
    assert EventService(db).batches.list(intervention) == []


def test_unknown_intervention_raises_without_batch(db, importer):
    with pytest.raises(InterventionNotFoundError):
        _import(importer, new_id(), _events_json(_rec(1)))
    assert EventService(db).batches.list() == []


@pytest.mark.parametrize("kwargs", [dict(imported_by=" "), dict(intervention_id="int-2026-001")])
def test_invalid_import_parameters(importer, intervention, kwargs):
    params = dict(file_name="e.json", intervention_id=intervention, imported_by="op")
    params.update(kwargs)
    with pytest.raises(ValueError):
        importer.import_bytes(_events_json(_rec(1)), **params)


def test_oversized_file_is_failed_with_sha_of_the_whole_file(importer, intervention, tmp_path, monkeypatch):
    import hashlib

    monkeypatch.setattr(file_import, "MAX_FILE_BYTES", 50)
    path = tmp_path / "gros.json"
    path.write_bytes(_events_json(_rec(1), _rec(2)))
    report = importer.import_file(path, intervention_id=intervention, imported_by="op")
    assert report.batch.status == "failed" and "volumineux" in report.batch.error_list[0]["message"]
    assert report.batch.file_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report.batch.file_size == path.stat().st_size


def test_client_path_is_never_stored(importer, intervention):
    report = _import(importer, intervention, _events_json(_rec(1)), name="C:/Users/x/../secret/evts.json")
    assert report.batch.file_name == "evts.json"


# -- intégrité, atomicité, concurrence ------------------------------------------------------------


def test_import_batches_are_immutable(db, importer, intervention):
    batch = _import(importer, intervention, _events_json(_rec(1))).batch
    with pytest.raises(sqlite3.IntegrityError, match="non modifiable"):
        with db.transaction() as conn:
            conn.execute("UPDATE import_batches SET status = 'completed' WHERE id = ?", (batch.id,))
    with pytest.raises(sqlite3.IntegrityError, match="suppression interdite"):
        with db.transaction() as conn:
            conn.execute("DELETE FROM import_batches WHERE id = ?", (batch.id,))


def test_intervention_with_imports_cannot_be_deleted(db, importer, intervention):
    _import(importer, intervention, _events_json(_rec(1)))
    with pytest.raises(InterventionHasDependentsError) as info:
        InterventionRepository(db).delete(intervention)
    assert info.value.dependents == {"events": 1, "import_batches": 1}


def test_failure_during_write_rolls_back_batch_and_events(db, importer, intervention, events, monkeypatch):
    original = EventRepository.add
    calls = {"n": 0}

    def flaky(self, event, conn=None):
        calls["n"] += 1
        if calls["n"] == 2:
            raise sqlite3.OperationalError("panne simulée")
        return original(self, event, conn)

    monkeypatch.setattr(EventRepository, "add", flaky)
    with pytest.raises(sqlite3.OperationalError):
        _import(importer, intervention, _events_json(_rec(1), _rec(2), _rec(3)))
    monkeypatch.setattr(EventRepository, "add", original)
    assert events.count(EventFilter()) == 0
    assert EventService(db).batches.list() == []


def test_concurrent_imports_of_the_same_file_never_duplicate(db, intervention, events):
    data = _events_json(*[_rec(n) for n in range(1, 21)])
    barrier = threading.Barrier(4)
    errors: list[BaseException] = []

    def worker():
        barrier.wait()
        try:
            EventImporter(db, clock=fixed_clock).import_bytes(
                data, file_name="e.json", intervention_id=intervention, imported_by="op")
        except BaseException as exc:  # noqa: BLE001 - collecté pour l'assertion
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert events.count(EventFilter(intervention_id=intervention)) == 20
    batches = EventService(db).batches.list(intervention)
    assert len(batches) == 4
    assert sum(b.inserted_count for b in batches) == 20


def test_provenance_of_imported_event(db, importer, intervention, events):
    report = _import(importer, intervention, _events_json(_rec(1)))
    event = events.list_by_batch(report.batch.id)[0]
    provenance = EventService(db).provenance(event)
    assert provenance.origin == "import" and provenance.batch.id == report.batch.id
    assert provenance.label == "Import JSON « evenements.json », ligne 1"
    assert provenance.raw == _rec(1)


def test_examples_directory_exists():
    assert (EXAMPLES / "evenements_exemple_FICTIF.json").exists()
    assert Path(EXAMPLES / "evenements_exemple_FICTIF.csv").exists()
