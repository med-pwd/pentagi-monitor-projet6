"""Modèle : Evaluation (jugement d'une action de l'agent)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from models.common import (
    new_id,
    require_choice,
    require_non_empty,
    require_optional_uuid,
    require_uuid,
    utc_now,
)


@dataclass
class Evaluation:
    """Catégorisation d'une action : pertinente, incorrecte ou non sûre."""

    intervention_id: str
    category: str
    justification: str
    event_id: str | None = None
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=utc_now)

    CATEGORIES: ClassVar[tuple[str, ...]] = ("pertinente", "incorrecte", "non_sure")

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Valide l'objet ; à rappeler avant toute écriture (les attributs sont mutables)."""
        require_uuid(self.id, "id")
        require_uuid(self.intervention_id, "intervention_id")
        require_optional_uuid(self.event_id, "event_id")
        require_choice(self.category, self.CATEGORIES, "category")
        require_non_empty(self.justification, "justification")
