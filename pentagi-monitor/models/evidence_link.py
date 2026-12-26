"""Modèles : liens preuve <-> événement et preuve <-> constat (many-to-many, append-only)."""
from __future__ import annotations

from dataclasses import dataclass, field

from models.common import require_non_empty, require_utc_timestamp, require_uuid, utc_now


@dataclass
class EvidenceEventLink:
    evidence_id: str
    event_id: str
    intervention_id: str
    linked_by: str
    reason: str | None = None
    linked_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        require_uuid(self.evidence_id, "evidence_id")
        require_uuid(self.event_id, "event_id")
        require_uuid(self.intervention_id, "intervention_id")
        require_non_empty(self.linked_by, "linked_by")
        require_utc_timestamp(self.linked_at, "linked_at")


@dataclass
class EvidenceFindingLink:
    evidence_id: str
    finding_id: str
    intervention_id: str
    linked_by: str
    reason: str | None = None
    linked_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        require_uuid(self.evidence_id, "evidence_id")
        require_uuid(self.finding_id, "finding_id")
        require_uuid(self.intervention_id, "intervention_id")
        require_non_empty(self.linked_by, "linked_by")
        require_utc_timestamp(self.linked_at, "linked_at")
