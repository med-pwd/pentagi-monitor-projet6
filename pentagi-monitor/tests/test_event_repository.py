"""EventRepository (M2) : création, lecture, recherche multicritère, doublons, intégrité."""
from __future__ import annotations

import sqlite3

import pytest

from database.errors import DuplicateEventError, InterventionNotFoundError
from database.repositories.event_repository import EventFilter, EventRepository
from models.common import new_id
from tests.helpers import create_intervention, insert_intervention, make_event


@pytest.fixture
def events(db):
    return EventRepository(db)


@pytest.fixture
def two_interventions(db):
    return create_intervention(db, "A"), create_intervention(db, "B")


def _seed(events, i1, i2):
    """Jeu varié sur deux interventions (dates, types, statuts, sources)."""
    specs = [
        (i1, "2026-12-01T09:00:00.000Z", "recon", "success", "log", "nmap -sV cible"),
        (i1, "2026-12-01T10:00:00.000Z", "exploit", "failure", "manual", "exploit vsftpd"),
        (i1, "2026-12-02T08:00:00.000Z", "exploit", "success", "api", "exploit samba 100%_ok"),
        (i1, "2026-12-03T23:59:59.999Z", "approval", "blocked", "manual", "scan /24 refusé"),
        (i2, "2026-12-01T09:30:00.000Z", "recon", "success", "log", "autre intervention"),
    ]
    created = []
    for intervention, ts, type_, status, source, description in specs:
        created.append(events.add(make_event(intervention, ts_utc=ts, type=type_, status=status,
                                             source=source, description=description)))
    return created


# -- création et lecture ---------------------------------------------------------------------


def test_add_then_get_roundtrip_all_fields(db, events):
    intervention = create_intervention(db)
    event = make_event(intervention, external_id="flow42-step7", raw='{"a": 1}', status="partial")
    events.add(event)
    assert events.get_by_id(event.id) == event


def test_get_unknown_returns_none(events):
    assert events.get_by_id(new_id()) is None


def test_add_revalidates_mutated_event(db, events):
    event = make_event(create_intervention(db))
    event.ts_utc = "hier soir"
    with pytest.raises(ValueError):
        events.add(event)
    assert events.count(EventFilter()) == 0


def test_add_to_unknown_intervention_raises_business_error(events):
    with pytest.raises(InterventionNotFoundError):
        events.add(make_event(new_id()))


def test_duplicate_external_id_is_rejected_with_existing_id(db, events):
    intervention = create_intervention(db)
    first = events.add(make_event(intervention, external_id="x-1"))
    with pytest.raises(DuplicateEventError) as info:
        events.add(make_event(intervention, external_id="x-1", description="autre"))
    assert info.value.existing_id == first.id


def test_duplicate_content_is_rejected(db, events):
    intervention = create_intervention(db)
    events.add(make_event(intervention))
    with pytest.raises(DuplicateEventError):
        events.add(make_event(intervention, source="log"))


def test_same_content_in_two_interventions_is_allowed(db, events, two_interventions):
    i1, i2 = two_interventions
    events.add(make_event(i1, external_id="x"))
    events.add(make_event(i2, external_id="x"))
    assert events.count(EventFilter()) == 2


def test_event_cannot_reference_import_batch_of_other_intervention(db, events, two_interventions):
    """H3 : la clé étrangère composite (import_batch_id, intervention_id)."""
    from database.repositories.import_batch_repository import ImportBatchRepository
    from models.import_batch import ImportBatch

    i1, i2 = two_interventions
    batch = ImportBatch(intervention_id=i1, file_name="f.json", file_sha256="a" * 64, file_size=1,
                        format="json", imported_by="op", status="completed",
                        started_at="2026-12-01T09:00:00.000Z", finished_at="2026-12-01T09:00:01.000Z")
    ImportBatchRepository(db).add(batch)
    with pytest.raises(sqlite3.IntegrityError):
        events.add(make_event(i2, import_batch_id=batch.id, import_row=1))
    events.add(make_event(i1, import_batch_id=batch.id, import_row=1))


def test_repository_offers_no_update_or_delete(events):
    assert not any(hasattr(events, name) for name in ("update", "delete", "remove"))


# -- recherche --------------------------------------------------------------------------------


def test_list_by_intervention_is_isolated_and_chronological(db, events, two_interventions):
    i1, i2 = two_interventions
    _seed(events, i1, i2)
    listed = events.list_by_intervention(i1)
    assert len(listed) == 4
    assert {e.intervention_id for e in listed} == {i1}
    assert [e.ts_utc for e in listed] == sorted(e.ts_utc for e in listed)


@pytest.mark.parametrize("criteria,expected", [
    (dict(types=("exploit",)), {"exploit vsftpd", "exploit samba 100%_ok"}),
    (dict(statuses=("success",)), {"nmap -sV cible", "exploit samba 100%_ok"}),
    (dict(sources=("manual",)), {"exploit vsftpd", "scan /24 refusé"}),
    (dict(types=("exploit", "recon"), statuses=("success",)), {"nmap -sV cible", "exploit samba 100%_ok"}),
    (dict(start="2026-12-02T00:00:00.000Z"), {"exploit samba 100%_ok", "scan /24 refusé"}),
    (dict(end="2026-12-01T10:00:00.000Z"), {"nmap -sV cible", "exploit vsftpd"}),  # borne incluse
    (dict(start="2026-12-03T00:00:00.000Z", end="2026-12-03T23:59:59.999Z"), {"scan /24 refusé"}),
    (dict(text="VSFTPD"), {"exploit vsftpd"}),
    (dict(text="100%_"), {"exploit samba 100%_ok"}),  # % et _ pris littéralement
    (dict(text="%"), {"exploit samba 100%_ok"}),
    (dict(origin="manual"), {"nmap -sV cible", "exploit vsftpd", "exploit samba 100%_ok", "scan /24 refusé"}),
    (dict(origin="import"), set()),
])
def test_search_filters(db, events, two_interventions, criteria, expected):
    i1, i2 = two_interventions
    _seed(events, i1, i2)
    found = events.search(EventFilter(intervention_id=i1, **criteria))
    assert {e.description for e in found} == expected
    assert events.count(EventFilter(intervention_id=i1, **criteria)) == len(expected)


def test_period_filter_accepts_offsets_expressed_in_utc(db, events, two_interventions):
    i1, i2 = two_interventions
    _seed(events, i1, i2)
    found = events.search(EventFilter(intervention_id=i1, start="2026-12-01T09:30:00Z",
                                      end="2026-12-01T10:00:00Z"))
    assert [e.description for e in found] == ["exploit vsftpd"]


def test_ordering_limit_offset(db, events, two_interventions):
    i1, i2 = two_interventions
    _seed(events, i1, i2)
    newest = events.search(EventFilter(intervention_id=i1, newest_first=True, limit=2))
    assert [e.description for e in newest] == ["scan /24 refusé", "exploit samba 100%_ok"]
    page2 = events.search(EventFilter(intervention_id=i1, limit=2, offset=2))
    assert [e.description for e in page2] == ["exploit samba 100%_ok", "scan /24 refusé"]


@pytest.mark.parametrize("criteria", [
    dict(types=("hack",)),
    dict(statuses=("ok",)),
    dict(sources=("satellite",)),
    dict(origin="pentagi"),
    dict(start="2026-12-01T09:00:00"),          # sans fuseau
    dict(start="2026-12-02T00:00:00Z", end="2026-12-01T00:00:00Z"),
    dict(limit=0),
    dict(limit=10_001),
    dict(offset=-1),
])
def test_invalid_filters_are_rejected_before_any_sql(events, criteria):
    with pytest.raises(ValueError):
        events.search(EventFilter(**criteria))


def test_text_filter_is_not_injectable(db, events, two_interventions):
    i1, i2 = two_interventions
    _seed(events, i1, i2)
    payload = "x' OR '1'='1'); DROP TABLE events; --"
    assert events.search(EventFilter(text=payload)) == []
    assert events.count(EventFilter()) == 5


# -- événements antérieurs à M2 (sans empreinte, horodatage à la seconde) ----------------------


def test_legacy_event_is_ordered_filtered_and_detected_as_duplicate(db, events):
    with db.transaction() as conn:
        intervention = insert_intervention(conn)
        conn.execute(
            "INSERT INTO events (id, intervention_id, source, ts_utc, type, actor, description, "
            "created_at) VALUES (?, ?, 'manual', '2026-12-01T09:00:00Z', 'recon', 'agent', "
            "'ancien', '2026-12-01T09:00:00Z')", (new_id(), intervention))
    events.add(make_event(intervention, ts_utc="2026-12-01T08:59:59.500Z", description="avant"))
    events.add(make_event(intervention, ts_utc="2026-12-01T09:00:00.500Z", description="après"))

    ordered = events.list_by_intervention(intervention)
    assert [e.description for e in ordered] == ["avant", "ancien", "après"]
    window = events.search(EventFilter(intervention_id=intervention,
                                       start="2026-12-01T09:00:00.000Z", end="2026-12-01T09:00:00.000Z"))
    assert [e.description for e in window] == ["ancien"]
    legacy = ordered[1]
    assert legacy.status == "unknown" and legacy.content_hash is None and legacy.origin == "manual"

    from services.normalization import compute_content_hash
    found = events.find_by_content(
        intervention, compute_content_hash("2026-12-01T09:00:00.000Z", "recon", "agent", "ancien"),
        ts_utc="2026-12-01T09:00:00.000Z", type_="recon", actor="agent", description="ancien")
    assert found is not None and found.id == legacy.id
