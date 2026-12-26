"""EventService (M2) : saisie manuelle, normalisation, doublons, provenance."""
from __future__ import annotations

import json

import pytest

from database.errors import (
    DuplicateEventError,
    ExternalIdConflictError,
    InterventionNotFoundError,
)
from database.repositories.event_repository import EventFilter
from models.common import new_id
from services.event_service import EventService
from services.normalization import EventValidationError
from tests.helpers import create_intervention, fixed_clock


@pytest.fixture
def service(db):
    return EventService(db, clock=fixed_clock)


@pytest.fixture
def intervention(db):
    return create_intervention(db)


def _manual(service, intervention, **overrides):
    data = dict(ts_utc="2026-12-01T10:00:00+01:00", type="Recon", actor="  operateur ",
                description="nmap -sV 10.10.10.20")
    data.update(overrides)
    return service.create_manual_event(intervention, **data)


def test_manual_event_is_normalized_and_traceable(service, intervention):
    event = _manual(service, intervention, status="succès", details={"commande": "nmap"})
    assert event.ts_utc == "2026-12-01T09:00:00.000Z"
    assert (event.type, event.status, event.actor, event.source) == ("recon", "success", "operateur", "manual")
    assert event.origin == "manual" and event.import_batch_id is None and event.import_row is None
    assert len(event.content_hash) == 64
    raw = json.loads(event.raw)
    assert raw["ts_utc"] == "2026-12-01T10:00:00+01:00"  # valeur saisie conservée
    assert raw["details"] == {"commande": "nmap"}
    assert service.get_event(event.id) == event


def test_manual_event_source_is_always_manual(service, intervention):
    with pytest.raises(TypeError):
        service.create_manual_event(intervention, ts_utc="2026-12-01T09:00:00Z", type="recon",
                                    actor="a", description="d", source="api")


def test_unknown_intervention_is_rejected(service):
    with pytest.raises(InterventionNotFoundError):
        _manual(service, new_id())


@pytest.mark.parametrize("ts", ["2026-12-01T09:00:00", "pas une date", "", "2027-01-01T00:00:00Z"])
def test_invalid_or_future_dates_are_rejected_and_nothing_is_written(service, intervention, ts):
    with pytest.raises(EventValidationError) as info:
        _manual(service, intervention, ts_utc=ts)
    assert [e.field for e in info.value.errors] == ["ts_utc"]
    assert service.count(EventFilter(intervention_id=intervention)) == 0


def test_validation_lists_every_invalid_field(service, intervention):
    with pytest.raises(EventValidationError) as info:
        service.create_manual_event(intervention, ts_utc="x", type="hack", actor="", description="d",
                                    status="ok")
    assert {e.field for e in info.value.errors} == {"ts_utc", "type", "actor", "status"}


def test_identical_manual_event_is_a_duplicate(service, intervention):
    first = _manual(service, intervention)
    with pytest.raises(DuplicateEventError) as info:
        _manual(service, intervention, ts_utc="2026-12-01T09:00:00Z", type="recon", actor="operateur")
    assert info.value.existing_id == first.id
    assert service.count(EventFilter(intervention_id=intervention)) == 1


def test_external_id_reused_with_same_content_is_a_duplicate_not_a_conflict(service, intervention):
    _manual(service, intervention, external_id="step-1")
    with pytest.raises(DuplicateEventError) as info:
        _manual(service, intervention, external_id="step-1")
    assert not isinstance(info.value, ExternalIdConflictError)


def test_external_id_reused_with_other_content_is_a_conflict(service, intervention):
    first = _manual(service, intervention, external_id="step-1")
    with pytest.raises(ExternalIdConflictError) as info:
        _manual(service, intervention, external_id="step-1", description="autre chose")
    assert info.value.existing_id == first.id
    assert service.get_event(first.id).description == "nmap -sV 10.10.10.20"  # jamais écrasé


def test_same_event_in_another_intervention_is_independent(db, service, intervention):
    other = create_intervention(db, "autre")
    _manual(service, intervention, external_id="step-1")
    _manual(service, other, external_id="step-1")
    assert service.count(EventFilter()) == 2


def test_timeline_is_chronological_and_requires_intervention(service, intervention):
    _manual(service, intervention, ts_utc="2026-12-01T12:00:00Z", description="deux")
    _manual(service, intervention, ts_utc="2026-12-01T08:00:00Z", description="un")
    assert [e.description for e in service.timeline(intervention)] == ["un", "deux"]
    with pytest.raises(InterventionNotFoundError):
        service.timeline(new_id())


def test_provenance_of_manual_event(service, intervention):
    event = _manual(service, intervention)
    provenance = service.provenance(event)
    assert provenance.origin == "manual" and provenance.batch is None
    assert provenance.label == "Saisie manuelle dans PentAGI Monitor"
    assert provenance.raw["description"] == "nmap -sV 10.10.10.20"


def test_provenance_of_legacy_non_json_raw(db, service, intervention):
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO events (id, intervention_id, source, ts_utc, type, actor, description, raw, "
            "created_at) VALUES (?, ?, 'manual', '2026-12-01T09:00:00Z', 'recon', 'a', 'd', "
            "'texte libre', '2026-12-01T09:00:00Z')", (new_id(), intervention))
    event = service.timeline(intervention)[0]
    assert service.provenance(event).raw == "texte libre"
