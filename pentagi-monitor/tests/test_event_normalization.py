"""Normalisation des événements (M2) : dates UTC, valeurs contrôlées, empreinte."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from services.normalization import (
    EventValidationError,
    compute_content_hash,
    format_utc,
    normalize_event_record,
    normalize_external_id,
    normalize_status,
    normalize_timestamp,
)

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _record(**overrides):
    record = {"source": "log", "ts_utc": "2026-12-01T09:00:00Z", "type": "recon",
              "actor": "agent", "description": "scan"}
    record.update(overrides)
    return record


# -- dates -----------------------------------------------------------------------------


@pytest.mark.parametrize("value,expected", [
    ("2026-12-01T09:00:00Z", "2026-12-01T09:00:00.000Z"),
    ("2026-12-01T09:00:00z", "2026-12-01T09:00:00.000Z"),
    ("2026-12-01T10:00:00+01:00", "2026-12-01T09:00:00.000Z"),
    ("2026-12-01T04:30:00-04:30", "2026-12-01T09:00:00.000Z"),
    ("2026-12-01T09:00:00.123456Z", "2026-12-01T09:00:00.123Z"),
    ("2026-12-01 09:00:00+00:00", "2026-12-01T09:00:00.000Z"),
    ("  2026-12-01T09:00:00Z  ", "2026-12-01T09:00:00.000Z"),
    ("2026-12-01T00:30:00+02:00", "2026-11-30T22:30:00.000Z"),  # change de jour
])
def test_timestamp_is_normalized_to_utc(value, expected):
    assert normalize_timestamp(value, now=NOW) == expected


@pytest.mark.parametrize("value", [
    "2026-12-01T09:00:00",       # sans fuseau : ambigu, refusé
    "2026-12-01",                # date seule, sans fuseau
    "hier soir",
    "2026-13-01T00:00:00Z",
    "2026-12-01T25:00:00Z",
    "",
    "   ",
    None,
    1733043600,                  # epoch : non prévu par le contrat
    ["2026-12-01T09:00:00Z"],
])
def test_invalid_timestamps_are_rejected(value):
    with pytest.raises(ValueError):
        normalize_timestamp(value, now=NOW)


def test_naive_timestamp_error_explains_missing_timezone():
    with pytest.raises(ValueError, match="sans fuseau"):
        normalize_timestamp("2026-12-01T09:00:00", now=NOW)


def test_future_timestamp_rejected_beyond_tolerance():
    assert normalize_timestamp((NOW + timedelta(minutes=4)).isoformat(), now=NOW)
    with pytest.raises(ValueError, match="futur"):
        normalize_timestamp((NOW + timedelta(minutes=6)).isoformat(), now=NOW)
    assert normalize_timestamp((NOW + timedelta(days=1)).isoformat(), now=NOW, allow_future=True)


def test_datetime_input_must_be_timezone_aware():
    assert normalize_timestamp(NOW, now=NOW) == "2026-12-06T12:00:00.000Z"
    with pytest.raises(ValueError):
        normalize_timestamp(datetime(2026, 12, 1, 9, 0), now=NOW)


def test_canonical_format_sorts_chronologically():
    moments = [NOW - timedelta(milliseconds=ms) for ms in (0, 1, 999, 1000, 60_000, 86_400_000)]
    texts = [format_utc(m) for m in moments]
    assert sorted(texts) == [format_utc(m) for m in sorted(moments)]
    assert {len(t) for t in texts} == {24}


# -- valeurs contrôlées ----------------------------------------------------------------------


@pytest.mark.parametrize("value,expected", [
    ("success", "success"), ("SUCCESS", "success"), ("succès", "success"), ("Succes", "success"),
    ("échec", "failure"), ("failure", "failure"), ("partiel", "partial"),
    ("bloqué", "blocked"), ("blocked", "blocked"), (None, "unknown"), ("", "unknown"),
])
def test_status_values_and_journal_labels(value, expected):
    assert normalize_status(value) == expected


@pytest.mark.parametrize("value", ["ok", "done", "réussi", 1])
def test_unknown_status_rejected(value):
    with pytest.raises(ValueError):
        normalize_status(value)


def test_external_id_normalization():
    assert normalize_external_id("  flow42-step7 ") == "flow42-step7"
    assert normalize_external_id("") is None
    assert normalize_external_id(None) is None
    assert normalize_external_id(42) == "42"
    with pytest.raises(ValueError):
        normalize_external_id("x" * 257)
    with pytest.raises(ValueError):
        normalize_external_id({"id": 1})


def test_record_values_are_case_insensitive_and_trimmed():
    event = normalize_event_record(_record(source=" LOG ", type="Recon", actor=" agent "), now=NOW)
    assert (event.source, event.type, event.actor) == ("log", "recon", "agent")


def test_source_required_without_default():
    with pytest.raises(EventValidationError) as info:
        normalize_event_record(_record(source=None), now=NOW)
    assert [e.field for e in info.value.errors] == ["source"]
    assert normalize_event_record(_record(source=None), default_source="manual", now=NOW).source == "manual"


def test_all_field_errors_are_collected_at_once():
    record = {"source": "satellite", "ts_utc": "2026-12-01T09:00:00", "type": "hack",
              "status": "ok", "actor": "", "description": None}
    with pytest.raises(EventValidationError) as info:
        normalize_event_record(record, now=NOW)
    assert {e.field for e in info.value.errors} == {
        "source", "ts_utc", "type", "status", "actor", "description"}


@pytest.mark.parametrize("record", [[1, 2], "texte", None, 42])
def test_non_mapping_record_rejected(record):
    with pytest.raises(EventValidationError):
        normalize_event_record(record, now=NOW)


def test_length_limits():
    with pytest.raises(EventValidationError):
        normalize_event_record(_record(description="x" * 10_001), now=NOW)
    with pytest.raises(EventValidationError):
        normalize_event_record(_record(actor="x" * 257), now=NOW)


# -- traçabilité et empreinte ------------------------------------------------------------------


def test_raw_preserves_the_complete_original_record():
    original = _record(raw={"payload": [1, 2]}, champ_inconnu="conservé", ts_utc="2026-12-01T10:00:00+01:00")
    event = normalize_event_record(original, now=NOW)
    import json
    assert json.loads(event.raw) == original  # valeurs d'origine, non normalisées
    assert event.ts_utc == "2026-12-01T09:00:00.000Z"


def test_content_hash_identifies_the_same_fact():
    a = normalize_event_record(_record(ts_utc="2026-12-01T10:00:00+01:00", source="log",
                                       status="success", external_id="a"), now=NOW)
    b = normalize_event_record(_record(ts_utc="2026-12-01T09:00:00Z", source="manual",
                                       status=None, actor="  agent", external_id="b"), now=NOW)
    assert a.content_hash == b.content_hash
    c = normalize_event_record(_record(description="autre"), now=NOW)
    assert c.content_hash != a.content_hash
    assert len(a.content_hash) == 64


def test_content_hash_is_unambiguous():
    # Les séparateurs ne peuvent pas créer de collision entre champs.
    assert compute_content_hash("t", "recon", "a|b", "c") != compute_content_hash("t", "recon", "a", "b|c")
