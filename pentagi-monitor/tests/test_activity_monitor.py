"""Logique de la page Activity Monitor (sans Streamlit)."""
from __future__ import annotations

import json
from datetime import date

import pytest

from integrations.file_import import EventImporter
from services import activity_monitor as view
from services.event_service import EventService
from tests.helpers import create_intervention, fixed_clock


@pytest.fixture
def setup(db):
    intervention = create_intervention(db)
    service = EventService(db, clock=fixed_clock)
    manual = service.create_manual_event(intervention, ts_utc="2026-12-01T08:00:00Z", type="recon",
                                         actor="operateur", description="x" * 300, status="succès")
    data = json.dumps([{"external_id": "e1", "source": "log", "ts_utc": "2026-12-02T09:00:00Z",
                        "type": "exploit", "actor": "agent", "description": "exploit fictif"},
                       {"source": "log", "ts_utc": "pas une date", "type": "recon",
                        "actor": "agent", "description": "ligne invalide"}]).encode()
    report = EventImporter(db, clock=fixed_clock).import_bytes(
        data, file_name="lot.json", intervention_id=intervention, imported_by="op")
    return service, intervention, manual, report


def test_date_range_covers_whole_days_in_utc():
    assert view.date_range_to_utc(date(2026, 12, 1), date(2026, 12, 2)) == (
        "2026-12-01T00:00:00.000Z", "2026-12-02T23:59:59.999Z")
    assert view.date_range_to_utc(None, None) == (None, None)


def test_build_filter_validates_and_filters(setup):
    service, intervention, manual, report = setup
    criteria = view.build_filter(intervention_id=intervention, start=date(2026, 12, 2),
                                 end=date(2026, 12, 2), types=["exploit"], origin="import")
    assert [e.external_id for e in service.search(criteria)] == ["e1"]
    with pytest.raises(ValueError):
        view.build_filter(intervention_id=intervention, start=date(2026, 12, 3), end=date(2026, 12, 1))
    with pytest.raises(ValueError):
        view.build_filter(intervention_id=intervention, types=["hack"])


def test_timeline_rows_show_labels_and_provenance(setup):
    service, intervention, manual, report = setup
    events = service.timeline(intervention)
    rows = view.timeline_rows(events, {report.batch.id: report.batch})
    assert [r["Type"] for r in rows] == ["Reconnaissance", "Exploitation"]
    assert rows[0]["Provenance"] == "Saisie manuelle"
    assert rows[1]["Provenance"] == "Import JSON « lot.json », ligne 1"
    assert rows[0]["Statut"] == "Succès" and rows[1]["Statut"] == "Inconnu"
    assert len(rows[0]["Description"]) == view.DESCRIPTION_PREVIEW
    assert view.type_counts(events) == {"Reconnaissance": 1, "Exploitation": 1}


def test_timeline_rows_tolerate_unknown_batch(setup):
    service, intervention, manual, report = setup
    imported = [e for e in service.timeline(intervention) if e.origin == "import"]
    assert view.timeline_rows(imported, {})[0]["Provenance"].startswith("Import (lot ")


def test_event_details_include_file_traceability(setup):
    service, intervention, manual, report = setup
    imported = [e for e in service.timeline(intervention) if e.origin == "import"][0]
    details = view.event_details(imported, service.provenance(imported))
    assert details["Fichier importé"] == "lot.json"
    assert details["SHA-256 du fichier"] == report.batch.file_sha256
    assert details["Ligne dans le fichier"] == 1
    manual_details = view.event_details(manual, service.provenance(manual))
    assert "Fichier importé" not in manual_details
    assert view.raw_for_display(service.provenance(manual))["status"] == "succès"


def test_import_summary_levels(setup, db):
    service, intervention, manual, report = setup
    level, message = view.import_summary(report)
    assert level == "warning" and "1 inséré(s)" in message and "1 ligne(s) rejetée(s)" in message
    again = EventImporter(db, clock=fixed_clock).import_bytes(
        b"[]", file_name="vide.json", intervention_id=intervention, imported_by="op")
    assert view.import_summary(again)[0] == "error"


def test_batch_rows_and_errors(setup):
    service, intervention, manual, report = setup
    rows = view.batch_rows(service.batches.list(intervention))
    assert rows[0]["Statut"] == "Terminé avec erreurs" and rows[0]["Erreurs"] == 1
    errors = view.errors_for_display(report.batch)
    assert errors == [{"Ligne": 2, "Champ": "ts_utc", "Erreur": errors[0]["Erreur"]}]
