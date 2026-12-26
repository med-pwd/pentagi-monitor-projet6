"""Tests du InterventionRepository (CRUD + validation + persistance)."""
from __future__ import annotations

import pytest

from database.errors import InterventionHasDependentsError
from database.repositories.intervention_repository import InterventionRepository
from models.intervention import Intervention
from tests.helpers import insert_event, insert_evidence


def _sample(**overrides) -> Intervention:
    data = dict(title="Test intrusion", target_ip="10.10.10.20", operator="equipe")
    data.update(overrides)
    return Intervention(**data)


def test_create_then_get_by_id(repo):
    inter = _sample()
    repo.create(inter)
    fetched = repo.get_by_id(inter.id)
    assert fetched is not None
    assert fetched.id == inter.id
    assert fetched.title == "Test intrusion"
    assert fetched.target_ip == "10.10.10.20"
    assert fetched.status == "planned"


def test_get_all_returns_every_intervention(repo):
    repo.create(_sample(title="A"))
    repo.create(_sample(title="B"))
    rows = repo.get_all()
    assert len(rows) == 2
    assert {i.title for i in rows} == {"A", "B"}


def test_update_persists_changes(repo):
    inter = _sample()
    repo.create(inter)
    inter.status = "running"
    inter.started_at = "2026-12-06T18:00:00Z"
    repo.update(inter)
    fetched = repo.get_by_id(inter.id)
    assert fetched.status == "running"
    assert fetched.started_at == "2026-12-06T18:00:00Z"
    assert fetched.updated_at >= fetched.created_at


def test_delete_removes_intervention(repo):
    inter = _sample()
    repo.create(inter)
    assert repo.delete(inter.id) is True
    assert repo.get_by_id(inter.id) is None


def test_exists(repo):
    inter = _sample()
    assert repo.exists(inter.id) is False
    repo.create(inter)
    assert repo.exists(inter.id) is True


def test_invalid_data_is_rejected():
    with pytest.raises(ValueError):
        Intervention(title="", target_ip="10.10.10.20", operator="equipe")
    with pytest.raises(ValueError):
        Intervention(title="ok", target_ip="10.10.10.20", operator="equipe", status="bogus")


def test_update_nonexistent_raises(repo):
    ghost = _sample()
    with pytest.raises(KeyError):
        repo.update(ghost)


def test_delete_nonexistent_returns_false(repo):
    assert repo.delete("id-inexistant") is False


def test_get_nonexistent_returns_none(repo):
    assert repo.get_by_id("id-inexistant") is None


def test_data_persists_across_repository_instances(db):
    first = InterventionRepository(db)
    inter = _sample(title="Persistance")
    first.create(inter)
    second = InterventionRepository(db)
    reloaded = second.get_by_id(inter.id)
    assert reloaded is not None
    assert reloaded.title == "Persistance"


# -- Régressions : revalidation, horodatage, suppression protégée (H1, H2) ---------

def test_create_revalidates_mutated_object(repo):
    inter = _sample()
    inter.id = None  # mutation après construction : __post_init__ ne la voit pas
    with pytest.raises(ValueError):
        repo.create(inter)
    assert repo.get_all() == []


def test_update_revalidates_before_writing(repo):
    inter = _sample()
    repo.create(inter)
    inter.status = "bogus"
    with pytest.raises(ValueError):  # erreur métier, plus sqlite3.IntegrityError
        repo.update(inter)
    assert repo.get_by_id(inter.id).status == "planned"


def test_failed_update_does_not_touch_object(repo):
    ghost = _sample()
    ghost.updated_at = "2000-01-01T00:00:00Z"
    with pytest.raises(KeyError):
        repo.update(ghost)
    assert ghost.updated_at == "2000-01-01T00:00:00Z"


def test_successful_update_refreshes_updated_at(repo):
    inter = _sample()
    inter.updated_at = "2000-01-01T00:00:00Z"
    repo.create(inter)
    repo.update(inter)
    assert inter.updated_at != "2000-01-01T00:00:00Z"
    assert repo.get_by_id(inter.id).updated_at == inter.updated_at


def test_delete_with_dependents_raises_business_error(db, repo):
    inter = _sample()
    repo.create(inter)
    with db.transaction() as conn:
        insert_event(conn, inter.id)
        insert_evidence(conn, inter.id)
    with pytest.raises(InterventionHasDependentsError) as info:
        repo.delete(inter.id)
    assert info.value.dependents == {"events": 1, "evidences": 1}
    assert repo.exists(inter.id)
    assert repo.count_dependents(inter.id)["events"] == 1
