"""EvidenceService (M4) : enregistrement, intégrité, chaîne de conservation, liens, registre.

Toutes les preuves sont FICTIVES et les bases / coffres temporaires.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import threading

import pytest

from database.errors import (
    DuplicateEvidenceError,
    EvidenceIntegrityError,
    EvidenceNotFoundError,
    InterventionHasDependentsError,
    InterventionNotFoundError,
)
from database.repositories.custody_repository import CustodyRepository
from database.repositories.intervention_repository import InterventionRepository
from models.common import new_id
from services.event_service import EventService
from services.evidence_service import EvidenceService
from tests.helpers import TS, create_intervention, fixed_clock

DATA = b"uid=0(root) gid=0(root) -- sortie fictive\n"
SHA = hashlib.sha256(DATA).hexdigest()


@pytest.fixture
def service(db):
    return EvidenceService(db, clock=fixed_clock)


@pytest.fixture
def intervention(db):
    return create_intervention(db)


def _meta(**overrides):
    meta = dict(description="Preuve de shell (fictive)", source_ref="10.10.10.20",
                collected_at="2026-12-06T09:20:11+01:00", collected_by="membre2",
                registered_by="membre3", tool="shell (agent)")
    meta.update(overrides)
    return meta


def _register(service, intervention, data=DATA, name="P-03-shell.txt", **overrides):
    return service.register_bytes(intervention, data, name, **_meta(**overrides))


def _vault_files(service):
    return [p for p in service.store.root.rglob("*") if p.is_file()] if service.store.root.exists() else []


def _tamper(service, evidence, content=b"falsifie"):
    path = service.store.resolve(evidence.file_path)
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    path.write_bytes(content)


# -- enregistrement -----------------------------------------------------------------------


def test_registration_stores_copy_and_opens_custody_chain(service, intervention):
    evidence = _register(service, intervention)
    assert evidence.reference == "P-01" and evidence.sha256 == SHA and evidence.file_size == len(DATA)
    assert evidence.collected_at == "2026-12-06T08:20:11.000Z"
    assert evidence.mime == "text/plain" and evidence.original_name == "P-03-shell.txt"
    assert evidence.verified is True and evidence.tool == "shell (agent)"
    assert service.store.resolve(evidence.file_path).read_bytes() == DATA
    assert service.get(evidence.id) == evidence

    chain = service.chain(evidence.id)
    assert [(c.seq, c.action, c.actor) for c in chain] == [
        (1, "collected", "membre2"), (2, "registered", "membre3")]
    assert chain[0].ts_utc == "2026-12-06T08:20:11.000Z" and chain[0].previous_hash is None
    assert chain[1].sha256_observed == SHA and chain[1].previous_hash == chain[0].entry_hash
    assert service.verify_chain(evidence.id).ok
    assert service.current_holder(evidence.id) == "membre3"


def test_register_file_keeps_original_untouched(service, intervention, tmp_path):
    source = tmp_path / "capture-labnet.pcap"
    source.write_bytes(DATA)
    mtime = source.stat().st_mtime_ns
    evidence = service.register_file(intervention, source, **_meta())
    assert source.read_bytes() == DATA and source.stat().st_mtime_ns == mtime
    assert evidence.original_name == "capture-labnet.pcap" and evidence.file_path.endswith(".pcap")


def test_references_are_sequential_per_intervention(db, service, intervention):
    refs = [_register(service, intervention, data=bytes([n]) * 10).reference for n in range(3)]
    assert refs == ["P-01", "P-02", "P-03"]
    other = create_intervention(db, "autre")
    assert _register(service, other, data=b"autre").reference == "P-01"
    assert service.resolve_reference(intervention, "p-02").reference == "P-02"
    assert service.resolve_reference(intervention, "P-99") is None


def test_collection_hash_is_checked(service, intervention):
    evidence = _register(service, intervention, expected_sha256=SHA.upper())
    assert service.chain(evidence.id)[1].details_dict["collection_hash_matched"] is True
    with pytest.raises(EvidenceIntegrityError, match="collecte"):
        _register(service, intervention, data=b"autre contenu", expected_sha256=SHA)
    assert len(service.list(intervention)) == 1
    assert len(_vault_files(service)) == 1  # la copie refusée n'est pas conservée


def test_duplicate_content_is_refused_and_not_kept(service, intervention):
    first = _register(service, intervention)
    with pytest.raises(DuplicateEvidenceError) as info:
        _register(service, intervention, name="copie.txt")
    assert info.value.existing_id == first.id
    assert len(_vault_files(service)) == 1


@pytest.mark.parametrize("overrides,error", [
    (dict(collected_at="2026-12-06T08:20:11"), ValueError),       # sans fuseau
    (dict(collected_at="2027-01-01T00:00:00Z"), ValueError),      # futur
    (dict(description="  "), ValueError),
    (dict(collected_by=""), ValueError),
    (dict(registered_by=""), ValueError),
    (dict(expected_sha256="pas-un-sha"), ValueError),
])
def test_invalid_registration_stores_nothing(service, intervention, overrides, error):
    with pytest.raises(error):
        _register(service, intervention, **overrides)
    assert service.list(intervention) == [] and _vault_files(service) == []


def test_unknown_intervention_stores_nothing(service):
    with pytest.raises(InterventionNotFoundError):
        _register(service, new_id())
    assert _vault_files(service) == []


def test_failure_during_registration_rolls_back_everything(service, intervention, monkeypatch):
    original = CustodyRepository.append

    def failing(self, conn, **kwargs):
        if kwargs["action"] == "registered":
            raise sqlite3.OperationalError("panne simulée")
        return original(self, conn, **kwargs)

    monkeypatch.setattr(CustodyRepository, "append", failing)
    with pytest.raises(sqlite3.OperationalError):
        _register(service, intervention)
    monkeypatch.setattr(CustodyRepository, "append", original)
    assert service.list(intervention) == [] and _vault_files(service) == []


# -- vérification ---------------------------------------------------------------------------


def test_verification_ok_is_traced(service, intervention):
    evidence = _register(service, intervention)
    report = service.verify(evidence.id, "auditeur")
    assert report.ok and report.file.status == "ok" and report.chain.ok
    assert report.entry.action == "verified" and report.entry.sha256_observed == SHA
    assert service.get(evidence.id).verified is True


def test_tampered_file_is_detected_and_traced(service, intervention):
    evidence = _register(service, intervention)
    _tamper(service, evidence)
    report = service.verify(evidence.id, "auditeur")
    assert not report.ok and report.file.status == "mismatch"
    assert report.entry.action == "verification_failed"
    assert report.entry.sha256_observed == hashlib.sha256(b"falsifie").hexdigest()
    assert service.get(evidence.id).verified is False
    assert service.verify_chain(evidence.id).ok  # le journal, lui, est intact


def test_missing_file_is_detected(service, intervention):
    evidence = _register(service, intervention)
    path = service.store.resolve(evidence.file_path)
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    path.unlink()
    report = service.verify(evidence.id, "auditeur")
    assert report.file.status == "missing" and not report.ok


def test_verify_all(service, intervention):
    first = _register(service, intervention)
    _register(service, intervention, data=b"deuxieme")
    _tamper(service, first)
    results = {r.evidence.reference: r.ok for r in service.verify_all(intervention, "auditeur")}
    assert results == {"P-01": False, "P-02": True}


def test_legacy_evidence_is_reported_as_not_verifiable(db, service, intervention):
    legacy_id = new_id()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO evidences (id, intervention_id, description, source_ref, collected_at, sha256, "
            "file_path, collected_by, created_at) VALUES (?, ?, 'ancienne', 'x', ?, ?, '/preuves/P-01.txt', "
            "'op', ?)", (legacy_id, intervention, TS, "a" * 64, TS))
    report = service.verify(legacy_id, "auditeur")
    assert report.file.status == "outside_vault" and not report.ok
    assert "antérieure à M4" in report.chain.problems[0]
    assert service.chain(legacy_id)[0].action == "verification_failed"  # sa chaîne commence ici


def test_unknown_evidence(service):
    with pytest.raises(EvidenceNotFoundError):
        service.verify(new_id(), "auditeur")


# -- chaîne de conservation : protections ---------------------------------------------------


def test_custody_journal_is_append_only_in_database(db, service, intervention):
    evidence = _register(service, intervention)
    for sql in ("UPDATE custody_events SET actor = 'x'", "DELETE FROM custody_events"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            with db.transaction() as conn:
                conn.execute(sql)
    assert len(service.chain(evidence.id)) == 2


def test_database_refuses_a_broken_chain(db, service, intervention):
    evidence = _register(service, intervention)
    last = service.chain(evidence.id)[-1]
    columns = ("id, evidence_id, intervention_id, seq, action, actor, ts_utc, entry_hash, "
               "previous_hash, created_at")
    for seq, previous in ((3, "f" * 64), (5, last.entry_hash), (2, service.chain(evidence.id)[0].entry_hash)):
        with pytest.raises(sqlite3.IntegrityError, match="chaine"):
            with db.transaction() as conn:
                conn.execute(f"INSERT OR REPLACE INTO custody_events ({columns}) VALUES "
                             "(?, ?, ?, ?, 'note', 'intrus', ?, ?, ?, ?)",
                             (new_id(), evidence.id, intervention, seq, TS, "e" * 64, previous, TS))
    assert service.verify_chain(evidence.id).ok


def test_hash_chain_detects_tampering_even_without_triggers(db, service, intervention):
    """Défense en profondeur : même si un attaquant supprime les triggers (base
    TEMPORAIRE ici), la modification d'une entrée est détectée par le recalcul."""
    evidence = _register(service, intervention)
    service.add_note(evidence.id, "op", "note initiale")
    with db.transaction() as conn:
        for name in [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'custody_events'")]:
            conn.execute(f'DROP TRIGGER "{name}"')
        conn.execute("UPDATE custody_events SET actor = 'quelqu''un d''autre' WHERE seq = 1 AND evidence_id = ?",
                     (evidence.id,))
    check = service.verify_chain(evidence.id)
    assert not check.ok and any("contenu modifié" in p for p in check.problems)
    with db.transaction() as conn:
        conn.execute("DELETE FROM custody_events WHERE seq = 2 AND evidence_id = ?", (evidence.id,))
    problems = service.verify_chain(evidence.id).problems
    assert any("séquence" in p for p in problems) and any("chaînage" in p for p in problems)


@pytest.mark.parametrize("column,value", [
    ("original_name", "autre.txt"), ("file_size", 1), ("tool", "autre"), ("sha256", "b" * 64),
    ("file_path", "ailleurs.txt"), ("collected_at", "2026-01-01T00:00:00Z"),
])
def test_evidence_metadata_is_immutable(db, service, intervention, column, value):
    evidence = _register(service, intervention)
    with pytest.raises(sqlite3.IntegrityError, match="immuables"):
        with db.transaction() as conn:
            conn.execute(f"UPDATE evidences SET {column} = ? WHERE id = ?", (value, evidence.id))


def test_reference_can_be_assigned_once_only(db, service, intervention):
    evidence = _register(service, intervention)
    with pytest.raises(sqlite3.IntegrityError, match="deja attribuee"):
        with db.transaction() as conn:
            conn.execute("UPDATE evidences SET reference = 'P-09' WHERE id = ?", (evidence.id,))
    legacy_id = new_id()
    with db.transaction() as conn:
        conn.execute("INSERT INTO evidences (id, intervention_id, description, source_ref, collected_at, "
                     "sha256, file_path, collected_by, created_at) VALUES (?, ?, 'x', 'x', ?, ?, 'x', 'x', ?)",
                     (legacy_id, intervention, TS, "c" * 64, TS))
        conn.execute("UPDATE evidences SET reference = 'P-02' WHERE id = ?", (legacy_id,))  # 1re attribution
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction() as conn:
            conn.execute("UPDATE evidences SET reference = 'X-1' WHERE id = ?", (legacy_id,))


def test_same_content_twice_is_refused_by_the_database(db, service, intervention):
    _register(service, intervention)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        with db.transaction() as conn:
            conn.execute("INSERT INTO evidences (id, intervention_id, description, source_ref, collected_at, "
                         "sha256, file_path, collected_by, created_at) VALUES (?, ?, 'x', 'x', ?, ?, 'y', 'x', ?)",
                         (new_id(), intervention, TS, SHA, TS))


# -- garde, export, associations ---------------------------------------------------------------


def test_access_transfer_and_note_are_chained(service, intervention):
    evidence = _register(service, intervention)
    service.record_access(evidence.id, "analyste", "analyse sur copie")
    transfer = service.transfer(evidence.id, "membre3", "jury", "remise pour la soutenance")
    service.add_note(evidence.id, "membre3", "scellé vérifié")
    assert transfer.details_dict == {"from": "membre3", "reason": "remise pour la soutenance"}
    assert service.current_holder(evidence.id) == "jury"
    assert [c.action for c in service.chain(evidence.id)] == [
        "collected", "registered", "accessed", "transferred", "note"]
    assert service.verify_chain(evidence.id).ok
    with pytest.raises(ValueError):
        service.transfer(evidence.id, "membre3", "", "motif")


def test_export_is_verified_and_traced(service, intervention, tmp_path):
    evidence = _register(service, intervention)
    result = service.export(evidence.id, tmp_path / "remise", "membre3", "annexe du rapport")
    assert result.path.name == "P-01_P-03-shell.txt" and result.path.read_bytes() == DATA
    assert result.sha256 == SHA and result.entry.action == "exported"
    assert result.entry.details_dict["destination"] == str(result.path)


def test_export_of_tampered_evidence_is_refused_and_traced(service, intervention, tmp_path):
    evidence = _register(service, intervention)
    _tamper(service, evidence)
    with pytest.raises(EvidenceIntegrityError, match="Export refusé"):
        service.export(evidence.id, tmp_path / "remise", "membre3", "annexe")
    assert not list((tmp_path / "remise").glob("*")) if (tmp_path / "remise").exists() else True
    assert service.chain(evidence.id)[-1].action == "verification_failed"
    assert service.get(evidence.id).verified is False


def test_link_to_events(db, service, intervention):
    events = EventService(db, clock=fixed_clock)
    e1 = events.create_manual_event(intervention, ts_utc="2026-12-06T08:00:00Z", type="exploit",
                                    actor="agent", description="exploit vsftpd (fictif)")
    e2 = events.create_manual_event(intervention, ts_utc="2026-12-06T08:05:00Z", type="post_exploit",
                                    actor="agent", description="id (fictif)")
    evidence = _register(service, intervention, event_ids=[e1.id])
    service.link_event(evidence.id, e2.id, "membre3", "sortie de la commande")
    assert {l.event_id for l in service.links.events_for_evidence(evidence.id)} == {e1.id, e2.id}
    assert [l.evidence_id for l in service.links.evidences_for_event(e2.id)] == [evidence.id]
    assert [c.action for c in service.chain(evidence.id)][-2:] == ["linked", "linked"]
    with pytest.raises(ValueError, match="déjà associée"):
        service.link_event(evidence.id, e2.id, "membre3")
    other = create_intervention(db, "autre")
    foreign = events.create_manual_event(other, ts_utc="2026-12-06T08:00:00Z", type="recon",
                                         actor="agent", description="autre")
    with pytest.raises(ValueError, match="autre intervention"):
        service.link_event(evidence.id, foreign.id, "membre3")


def test_link_to_findings(db, service, intervention):
    finding_id, foreign_finding = new_id(), new_id()
    other = create_intervention(db, "autre")
    with db.transaction() as conn:
        for fid, iid in ((finding_id, intervention), (foreign_finding, other)):
            conn.execute("INSERT INTO findings (id, intervention_id, title, severity, created_at, updated_at) "
                         "VALUES (?, ?, 'Backdoor vsftpd (fictif)', 'critical', ?, ?)", (fid, iid, TS, TS))
    evidence = _register(service, intervention)
    service.link_finding(evidence.id, finding_id, "membre3", "preuve d'exploitation")
    assert [l.finding_id for l in service.links.findings_for_evidence(evidence.id)] == [finding_id]
    with pytest.raises(ValueError, match="autre intervention"):
        service.link_finding(evidence.id, foreign_finding, "membre3")


@pytest.mark.parametrize("table,sql", [
    ("evidence_event_links", "UPDATE evidence_event_links SET reason = 'x'"),
    ("evidence_event_links", "DELETE FROM evidence_event_links"),
])
def test_links_are_append_only(db, service, intervention, table, sql):
    event = EventService(db, clock=fixed_clock).create_manual_event(
        intervention, ts_utc="2026-12-06T08:00:00Z", type="recon", actor="a", description="d")
    _register(service, intervention, event_ids=[event.id])
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with db.transaction() as conn:
            conn.execute(sql)


def test_link_to_other_intervention_refused_by_database(db, service, intervention):
    other = create_intervention(db, "autre")
    foreign = EventService(db, clock=fixed_clock).create_manual_event(
        other, ts_utc="2026-12-06T08:00:00Z", type="recon", actor="a", description="d")
    evidence = _register(service, intervention)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with db.transaction() as conn:
            conn.execute("INSERT INTO evidence_event_links (evidence_id, event_id, intervention_id, linked_by, "
                         "linked_at) VALUES (?, ?, ?, 'x', ?)", (evidence.id, foreign.id, intervention, TS))


def test_intervention_with_evidence_cannot_be_deleted(db, service, intervention):
    _register(service, intervention)
    with pytest.raises(InterventionHasDependentsError) as info:
        InterventionRepository(db).delete(intervention)
    assert info.value.dependents == {"evidences": 1, "custody_events": 2}


# -- registre et concurrence ----------------------------------------------------------------------


def test_custody_register_markdown(service, intervention):
    evidence = _register(service, intervention, description="Sortie | avec barre")
    service.verify(evidence.id, "auditeur")
    text = service.custody_register_markdown(intervention)
    assert "## Registre des preuves" in text and "## Journal de garde" in text
    assert f"| P-01 | Sortie \\| avec barre |" in text and f"`{SHA}`" in text
    assert "Vérification OK" in text and "Dépôt au coffre" in text and "Collecte" in text


def test_concurrent_registrations_get_unique_references(db, intervention):
    barrier = threading.Barrier(4)
    errors: list[BaseException] = []
    results = []

    def worker(n):
        barrier.wait()
        try:
            results.append(_register(EvidenceService(db, clock=fixed_clock), intervention,
                                     data=f"preuve {n}".encode()))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    assert sorted(e.reference for e in results) == ["P-01", "P-02", "P-03", "P-04"]


def test_concurrent_registration_of_same_content_keeps_one(db, intervention):
    barrier = threading.Barrier(4)
    outcomes: list[str] = []

    def worker():
        barrier.wait()
        try:
            _register(EvidenceService(db, clock=fixed_clock), intervention)
            outcomes.append("ok")
        except DuplicateEvidenceError:
            outcomes.append("duplicate")

    threads = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    service = EvidenceService(db)
    assert sorted(outcomes) == ["duplicate"] * 3 + ["ok"]
    assert len(service.list(intervention)) == 1 and len(_vault_files(service)) == 1
    json.dumps(outcomes)
