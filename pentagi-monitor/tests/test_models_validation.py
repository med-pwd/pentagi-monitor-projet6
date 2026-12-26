"""Validation des identifiants dans les 7 modèles (audit H1, couche Python)."""
from __future__ import annotations

import uuid

import pytest

from models import (
    Approval,
    Evaluation,
    Event,
    Evidence,
    Finding,
    Intervention,
    ReportCorrection,
)

PARENT = str(uuid.uuid4())
TS = "2026-01-01T00:00:00Z"

VALID_KWARGS = {
    Intervention: dict(title="t", target_ip="10.0.0.1", operator="op"),
    Event: dict(intervention_id=PARENT, source="manual", ts_utc=TS, type="recon",
                actor="agent", description="nmap"),
    Approval: dict(intervention_id=PARENT, proposed_action="exploit", decision="approved",
                   decided_by="op", decided_at=TS),
    Evidence: dict(intervention_id=PARENT, description="capture", source_ref="pcap",
                   collected_at=TS, sha256="a" * 64, file_path="evidence/x", collected_by="op"),
    Finding: dict(intervention_id=PARENT, title="vuln", severity="high"),
    Evaluation: dict(intervention_id=PARENT, category="pertinente", justification="ok"),
    ReportCorrection: dict(intervention_id=PARENT, section="s", ai_text="a", error_type="H",
                           correction="c"),
}
MODELS = list(VALID_KWARGS)
CHILD_MODELS = [m for m in MODELS if m is not Intervention]
OPTIONAL_REFS = [(Approval, "event_id"), (Evaluation, "event_id"), (Finding, "evidence_id")]

INVALID_IDS = [
    None,
    "",
    "   ",
    "pas-un-uuid",
    "i1",
    str(uuid.uuid4()).upper(),             # non canonique
    "{" + str(uuid.uuid4()) + "}",         # non canonique
    str(uuid.uuid4()).replace("-", ""),    # non canonique
    123,
]


def _ids(values):
    return [repr(v) for v in values]


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_valid_model_gets_canonical_uuid(model):
    obj = model(**VALID_KWARGS[model])
    assert str(uuid.UUID(obj.id)) == obj.id


@pytest.mark.parametrize("bad", INVALID_IDS, ids=_ids(INVALID_IDS))
@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_model_rejects_invalid_id(model, bad):
    with pytest.raises(ValueError):
        model(**VALID_KWARGS[model], id=bad)


@pytest.mark.parametrize("bad", INVALID_IDS, ids=_ids(INVALID_IDS))
@pytest.mark.parametrize("model", CHILD_MODELS, ids=lambda m: m.__name__)
def test_model_rejects_invalid_intervention_id(model, bad):
    kwargs = {**VALID_KWARGS[model], "intervention_id": bad}
    with pytest.raises(ValueError):
        model(**kwargs)


@pytest.mark.parametrize("model,field", OPTIONAL_REFS, ids=lambda x: getattr(x, "__name__", x))
def test_optional_reference_accepts_none_and_uuid(model, field):
    assert getattr(model(**VALID_KWARGS[model], **{field: None}), field) is None
    ref = str(uuid.uuid4())
    assert getattr(model(**VALID_KWARGS[model], **{field: ref}), field) == ref


@pytest.mark.parametrize("bad", ["", "e1", 42], ids=_ids(["", "e1", 42]))
@pytest.mark.parametrize("model,field", OPTIONAL_REFS, ids=lambda x: getattr(x, "__name__", x))
def test_optional_reference_rejects_invalid_value(model, field, bad):
    with pytest.raises(ValueError):
        model(**VALID_KWARGS[model], **{field: bad})


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_validate_detects_mutation_after_construction(model):
    obj = model(**VALID_KWARGS[model])
    obj.validate()
    obj.id = None
    with pytest.raises(ValueError):
        obj.validate()
