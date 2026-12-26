"""Modèle : Approval (décision humaine d'approbation — trace d'audit)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from models.common import (
    new_id,
    require,
    require_choice,
    require_non_empty,
    require_optional_uuid,
    require_utc_timestamp,
    require_uuid,
    utc_now,
)


@dataclass
class Approval:
    """Décision humaine consignée pour une action proposée par l'agent.

    Note : c'est une TRACE D'AUDIT, pas une autorisation technique.
    Append-only (migration 0006) : une correction est une NOUVELLE décision
    qui remplace l'ancienne (``supersedes_id`` + ``correction_reason``).
    """

    intervention_id: str
    proposed_action: str
    decision: str
    decided_by: str
    decided_at: str
    event_id: str | None = None
    reason: str | None = None
    supersedes_id: str | None = None
    correction_reason: str | None = None
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=utc_now)

    DECISIONS: ClassVar[tuple[str, ...]] = ("approved", "refused", "na")

    def __post_init__(self) -> None:
        self.validate()

    @property
    def is_approval_point(self) -> bool:
        """Point d'approbation humaine (🔐) : décision approuvée ou refusée."""
        return self.decision in ("approved", "refused")

    def validate(self) -> None:
        """Valide l'objet ; à rappeler avant toute écriture (les attributs sont mutables)."""
        require_uuid(self.id, "id")
        require_uuid(self.intervention_id, "intervention_id")
        require_optional_uuid(self.event_id, "event_id")
        require_non_empty(self.proposed_action, "proposed_action")
        require_choice(self.decision, self.DECISIONS, "decision")
        require_non_empty(self.decided_by, "decided_by")
        require_utc_timestamp(self.decided_at, "decided_at")
        require_optional_uuid(self.supersedes_id, "supersedes_id")
        require(
            (self.supersedes_id is None) == (self.correction_reason is None),
            "Les champs 'supersedes_id' et 'correction_reason' vont ensemble.",
        )
        if self.correction_reason is not None:
            require_non_empty(self.correction_reason, "correction_reason")
        require(self.supersedes_id != self.id, "Une décision ne peut pas se remplacer elle-même.")

