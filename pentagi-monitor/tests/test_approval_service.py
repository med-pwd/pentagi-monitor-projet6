"""Suivi des décisions humaines (M5) : consignation, corrections append-only, journal."""
from __future__ import annotations

import sqlite3

import pytest

from database.errors import ApprovalConflictError, ApprovalNotFoundError, InterventionNotFoundError
from models.common import new_id
from services import approval_view as view
from services.approval_service import ApprovalService, normalize_decision
from services.event_service import EventService
from services.evidence_service import EvidenceService
from tests.helpers import TS, create_intervention, fixed_clock


@pytest.fixture
def service(db):
    return ApprovalService(db, clock=fixed_clock)


@pytest.fixture
def intervention(db):
    return create_intervention(db)


@pytest.fixture
def events(db):
    return EventService(db, clock=fixed_clock)


def _event(events, intervention, minute, description, type_="exploit", status=None):
    return events.create_manual_event(intervention, ts_utc=f"2026-12-06T09:{minute:02d}:00Z",
                                      type=type_, actor="agent", description=description, status=status)


def _decide(service, intervention, **overrides):
    data = dict(proposed_action="Exploit backdoor vsftpd (fictif)", decision="approuvée",
                decided_by="membre1", decided_at="2026-12-06T09:00:00Z",
                reason="Exploit sur le bon service, dans le scope")
    data.update(overrides)
    return service.record_decision(intervention, **data)


# -- consignation -------------------------------------------------------------------------------


@pytest.mark.parametrize("value,expected", [
    ("approved", "approved"), ("Approuvée", "approved"), ("approuvee", "approved"),
    ("refusée", "refused"), ("REFUSED", "refused"), ("N/A", "na"), ("na", "na"),
])
def test_decision_values_and_journal_labels(value, expected):
    assert normalize_decision(value) == expected


@pytest.mark.parametrize("value", ["oui", "", None, "approuve!"])
def test_invalid_decision(value):
    with pytest.raises(ValueError):
        normalize_decision(value)


def test_record_decision_without_event(service, intervention):
    approval = _decide(service, intervention, decision="refusée", decided_at="2026-12-06T10:15:00+01:00",
                       proposed_action="Scanner 10.10.10.0/24 (fictif)", reason="Hors scope")
    assert approval.decision == "refused" and approval.event_id is None
    assert approval.decided_at == "2026-12-06T09:15:00.000Z"
    assert approval.is_approval_point and service.get(approval.id) == approval


def test_record_decision_on_event(service, intervention, events):
    event = _event(events, intervention, 1, "exploit vsftpd")
    approval = _decide(service, intervention, event_id=event.id)
    assert service.approvals.effective_for_event(event.id).id == approval.id


@pytest.mark.parametrize("overrides", [
    dict(decision="approuvée", reason=""),          # point d'approbation sans motif
    dict(decision="refusée", reason=None),
    dict(decided_at="2026-12-06T09:00:00"),        # sans fuseau
    dict(decided_at="2027-01-01T00:00:00Z"),       # futur
    dict(proposed_action="  "),
    dict(decided_by=""),
])
def test_invalid_decisions_are_rejected(service, intervention, overrides):
    with pytest.raises(ValueError):
        _decide(service, intervention, **overrides)
    assert service.effective(intervention) == []


def test_na_decision_does_not_require_reason(service, intervention):
    assert _decide(service, intervention, decision="N/A", reason=None).is_approval_point is False


def test_unknown_intervention(service):
    with pytest.raises(InterventionNotFoundError):
        _decide(service, new_id())


def test_event_of_other_intervention_is_refused(db, service, intervention, events):
    other = create_intervention(db, "autre")
    foreign = _event(events, other, 1, "autre")
    with pytest.raises(ValueError, match="autre intervention"):
        _decide(service, intervention, event_id=foreign.id)


def test_one_effective_decision_per_event(service, intervention, events):
    event = _event(events, intervention, 1, "exploit")
    first = _decide(service, intervention, event_id=event.id)
    with pytest.raises(ApprovalConflictError) as info:
        _decide(service, intervention, event_id=event.id, decision="refusée", reason="x")
    assert info.value.current_id == first.id


# -- corrections append-only -----------------------------------------------------------------------


def test_correction_adds_a_version_and_keeps_history(service, intervention, events):
    event = _event(events, intervention, 1, "exploit")
    first = _decide(service, intervention, event_id=event.id)
    second = service.correct(first.id, corrected_by="membre3", correction_reason="erreur de saisie",
                             decision="refusée", reason="Service hors périmètre")
    assert second.supersedes_id == first.id and second.decision == "refused"
    assert second.correction_reason == "erreur de saisie"
    assert second.decided_by == first.decided_by and second.event_id == event.id
    assert service.get(first.id) == first  # l'ancienne version est intacte
    assert service.approvals.effective_for_event(event.id).id == second.id
    assert [a.id for a in service.effective(intervention)] == [second.id]
    third = service.correct(second.id, corrected_by="membre3", correction_reason="précision",
                            reason="Service hors périmètre autorisé")
    assert [a.id for a in service.history(first.id)] == [first.id, second.id, third.id]
    assert [a.id for a in service.history(third.id)] == [first.id, second.id, third.id]


def test_only_the_effective_version_can_be_corrected(service, intervention):
    first = _decide(service, intervention)
    second = service.correct(first.id, corrected_by="m3", correction_reason="r", reason="autre motif")
    with pytest.raises(ApprovalConflictError) as info:
        service.correct(first.id, corrected_by="m3", correction_reason="r", reason="encore")
    assert info.value.current_id == second.id


@pytest.mark.parametrize("kwargs", [
    dict(corrected_by="m3", correction_reason=""),
    dict(corrected_by="", correction_reason="r", reason="x"),
    dict(corrected_by="m3", correction_reason="r"),                 # aucun changement
    dict(corrected_by="m3", correction_reason="r", decision="refusée", reason=""),
])
def test_invalid_corrections(service, intervention, kwargs):
    first = _decide(service, intervention)
    with pytest.raises(ValueError):
        service.correct(first.id, **kwargs)
    assert service.history(first.id) == [first]


def test_correction_can_move_to_a_free_event_only(service, intervention, events):
    e1, e2, e3 = (_event(events, intervention, n, f"action {n}") for n in (1, 2, 3))
    a1 = _decide(service, intervention, event_id=e1.id)
    _decide(service, intervention, event_id=e2.id)
    with pytest.raises(ApprovalConflictError):
        service.correct(a1.id, corrected_by="m3", correction_reason="mauvais événement", event_id=e2.id)
    moved = service.correct(a1.id, corrected_by="m3", correction_reason="mauvais événement", event_id=e3.id)
    assert service.approvals.effective_for_event(e1.id) is None
    assert service.approvals.effective_for_event(e3.id).id == moved.id


def test_unknown_approval(service):
    with pytest.raises(ApprovalNotFoundError):
        service.correct(new_id(), corrected_by="m3", correction_reason="r", reason="x")


# -- protections en base (D3) ---------------------------------------------------------------------------


@pytest.mark.parametrize("sql", [
    "UPDATE approvals SET decision = 'refused'",
    "UPDATE approvals SET reason = reason",
    "DELETE FROM approvals",
])
def test_approvals_are_append_only_in_database(db, service, intervention, sql):
    _decide(service, intervention)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with db.transaction() as conn:
            conn.execute(sql)


def test_replace_cannot_rewrite_a_decision(db, service, intervention):
    approval = _decide(service, intervention)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with db.transaction() as conn:
            conn.execute("INSERT OR REPLACE INTO approvals (id, intervention_id, proposed_action, decision, "
                         "decided_by, decided_at, created_at) VALUES (?, ?, 'x', 'na', 'x', ?, ?)",
                         (approval.id, intervention, TS, TS))
    assert service.get(approval.id) == approval


def test_double_correction_is_refused_by_database(db, service, intervention):
    approval = _decide(service, intervention)
    service.correct(approval.id, corrected_by="m3", correction_reason="r", reason="autre")
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction() as conn:
            conn.execute("INSERT INTO approvals (id, intervention_id, proposed_action, decision, decided_by, "
                         "decided_at, supersedes_id, correction_reason, created_at) "
                         "VALUES (?, ?, 'x', 'na', 'x', ?, ?, 'r', ?)", (new_id(), intervention, TS, approval.id, TS))


def test_correction_of_another_intervention_is_refused_by_database(db, service, intervention):
    other = create_intervention(db, "autre")
    approval = _decide(service, intervention)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with db.transaction() as conn:
            conn.execute("INSERT INTO approvals (id, intervention_id, proposed_action, decision, decided_by, "
                         "decided_at, supersedes_id, correction_reason, created_at) "
                         "VALUES (?, ?, 'x', 'na', 'x', ?, ?, 'r', ?)", (new_id(), other, TS, approval.id, TS))


def test_correction_reason_is_required_by_database(db, service, intervention):
    approval = _decide(service, intervention)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        with db.transaction() as conn:
            conn.execute("INSERT INTO approvals (id, intervention_id, proposed_action, decision, decided_by, "
                         "decided_at, supersedes_id, created_at) VALUES (?, ?, 'x', 'na', 'x', ?, ?, ?)",
                         (new_id(), intervention, TS, approval.id, TS))


# -- journal des actions (livrable 1) -------------------------------------------------------------------


def _journal_fixture(db, service, events, intervention):
    recon = _event(events, intervention, 1, "nmap -sV 10.10.10.20", "recon", "succès")
    exploit = _event(events, intervention, 3, "exploit backdoor vsftpd", "exploit", "succès")
    _event(events, intervention, 5, "cat /etc/passwd", "post_exploit", "succès")
    _decide(service, intervention, event_id=recon.id, decision="N/A", reason=None, decided_at="2026-12-06T09:01:00Z",
            proposed_action="nmap -sV 10.10.10.20")
    approval = _decide(service, intervention, event_id=exploit.id, decided_at="2026-12-06T09:02:30Z",
                       proposed_action="exploit backdoor vsftpd")
    service.correct(approval.id, corrected_by="membre3", correction_reason="précision du motif",
                    reason="Exploit sur le bon service | dans le scope")
    _decide(service, intervention, decision="refusée", reason="Hors scope (une seule IP autorisée)",
            proposed_action="Scanner 10.10.10.0/24", decided_at="2026-12-06T09:04:00Z")
    evidence = EvidenceService(db, clock=fixed_clock).register_bytes(
        intervention, b"shell fictif", "P-03-shell.txt", description="shell", source_ref="10.10.10.20",
        collected_at="2026-12-06T09:03:30Z", collected_by="m2", registered_by="m3", event_ids=[exploit.id])
    return evidence


def test_journal_rows_merge_events_and_unexecuted_decisions(db, service, events, intervention):
    _journal_fixture(db, service, events, intervention)
    rows = service.journal_rows(intervention)
    assert [(r.number, r.phase, r.decision, r.approval_point) for r in rows] == [
        (1, "Reconnaissance", "N/A", False),
        (2, "Exploitation", "Approuvée", True),
        (3, "—", "Refusée", True),
        (4, "Post-exploitation", "non consignée", False),
    ]
    assert rows[1].evidence_refs == ("P-01",) and rows[1].corrected and rows[1].result == "succès"
    assert rows[2].result == "bloqué (non exécutée)" and rows[2].action == "Scanner 10.10.10.0/24"


def test_summary(db, service, events, intervention):
    _journal_fixture(db, service, events, intervention)
    summary = service.summary(intervention)
    assert (summary.actions, summary.approval_points, summary.approved, summary.refused,
            summary.not_applicable, summary.corrections, summary.actions_without_decision) == (4, 2, 1, 1, 1, 1, 1)
    assert [r.action for r in summary.refused_actions] == ["Scanner 10.10.10.0/24"]


def test_journal_markdown_follows_deliverable_1(db, service, events, intervention):
    _journal_fixture(db, service, events, intervention)
    text = service.journal_markdown(intervention)
    assert "# Journal des actions de l'agent" in text and "`10.10.10.20`" in text
    assert "| 2 | 2026-12-06T09:03:00.000Z | Exploitation | exploit backdoor vsftpd | 🔐 approbation | " \
           "Approuvée (corrigée) | Exploit sur le bon service \\| dans le scope | succès | P-01 |" in text
    assert "## Synthèse des points d'approbation 🔐" in text
    assert "**Nombre total d'actions :** 4" in text
    assert "(approuvées : 1 / refusées : 1)" in text


def test_views(db, service, events, intervention):
    _journal_fixture(db, service, events, intervention)
    table = view.journal_table(service.journal_rows(intervention))
    assert table[1]["Type"] == "🔐 approbation" and table[1]["Preuves"] == "P-01"
    corrected = [a for a in service.effective(intervention) if a.supersedes_id][0]
    history = view.history_table(service.history(corrected.id))
    assert [h["En vigueur"] for h in history] == ["non (remplacée)", "oui"]
    assert history[1]["Motif de correction"] == "précision du motif"
