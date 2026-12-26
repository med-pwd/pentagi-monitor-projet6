"""Interventions (M5) : création dans le périmètre, IP valide, transitions de statut, Overview."""
from __future__ import annotations

import dataclasses

import pytest

from database.connection import Database
from database.errors import InterventionNotFoundError, InterventionTransitionError, TargetOutOfScopeError
from models.common import new_id
from models.intervention import Intervention
from services.approval_service import ApprovalService
from services.evidence_service import EvidenceService
from services.intervention_service import InterventionService
from services.overview import build_overview
from tests.helpers import create_intervention, fixed_clock, make_settings


def _service(tmp_path, *scope):
    settings = dataclasses.replace(make_settings(tmp_path), allowed_targets=tuple(scope))
    db = Database(settings)
    db.initialize()
    return InterventionService(db, clock=fixed_clock)


@pytest.mark.parametrize("target", ["pas-une-ip", "10.10.10.256", "", "10.10.10.20; rm -rf /", "host.local"])
def test_model_requires_a_valid_ip(target):
    with pytest.raises(ValueError):
        Intervention(title="t", target_ip=target, operator="op")


def test_create_without_scope_accepts_any_valid_ip(tmp_path):
    service = _service(tmp_path)
    created = service.create(title=" Run 1 ", target_ip=" 10.10.10.20 ", operator="membre1")
    assert (created.title, created.target_ip, created.status) == ("Run 1", "10.10.10.20", "planned")
    assert service.repository.get_by_id(created.id) == created
    assert service.create(title="v6", target_ip="fe80::1", operator="op").target_ip == "fe80::1"


def test_scope_is_enforced(tmp_path):
    service = _service(tmp_path, "10.10.10.20/32")
    assert service.scope == ("10.10.10.20/32",)
    service.create(title="ok", target_ip="10.10.10.20", operator="op")
    for target in ("10.10.10.21", "8.8.8.8"):
        with pytest.raises(TargetOutOfScopeError):
            service.create(title="hors", target_ip=target, operator="op")
    assert len(service.repository.get_all()) == 1


def test_invalid_scope_configuration(tmp_path):
    with pytest.raises(ValueError, match="ALLOWED_TARGETS"):
        _service(tmp_path, "pas-un-reseau")


def test_status_transitions_set_timestamps(tmp_path):
    service = _service(tmp_path)
    created = service.create(title="t", target_ip="10.10.10.20", operator="op")
    started = service.start(created.id)
    assert started.status == "running" and started.started_at == "2026-12-06T12:00:00.000Z"
    ended = service.complete(created.id)
    assert ended.status == "completed" and ended.ended_at == "2026-12-06T12:00:00.000Z"
    for move in (service.start, service.complete, service.abort):
        with pytest.raises(InterventionTransitionError):
            move(created.id)


def test_planned_intervention_can_be_aborted(tmp_path):
    service = _service(tmp_path)
    created = service.create(title="t", target_ip="10.10.10.20", operator="op")
    assert service.abort(created.id).status == "aborted"
    with pytest.raises(InterventionNotFoundError):
        service.start(new_id())


def test_overview_aggregates_and_alerts(db):
    intervention = create_intervention(db)
    evidences = EvidenceService(db, clock=fixed_clock)
    evidence = evidences.register_bytes(intervention, b"preuve fictive", "p.txt", description="d",
                                        source_ref="s", collected_at="2026-12-06T09:00:00Z",
                                        collected_by="m2", registered_by="m3")
    approvals = ApprovalService(db, clock=fixed_clock)
    approvals.record_decision(intervention, proposed_action="scan /24", decision="refusée",
                              reason="hors scope", decided_by="m1", decided_at="2026-12-06T09:00:00Z")
    stats = build_overview(db, intervention)
    assert (stats.evidences_total, stats.evidences_verified) == (1, 1)
    assert (stats.approvals.refused, stats.approvals.actions) == (1, 1)
    assert stats.alerts == []
    import os, stat as st
    path = evidences.store.resolve(evidence.file_path)
    os.chmod(path, st.S_IREAD | st.S_IWRITE)
    path.write_bytes(b"x")
    evidences.verify(evidence.id, "auditeur")
    assert any("non vérifiée" in a for a in build_overview(db, intervention).alerts)
    with pytest.raises(InterventionNotFoundError):
        build_overview(db, new_id())
