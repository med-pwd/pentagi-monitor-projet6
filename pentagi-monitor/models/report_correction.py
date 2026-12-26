"""Modèle : ReportCorrection (erreur/omission corrigée dans le rapport de l'IA)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from models.common import (
    new_id,
    require_choice,
    require_non_empty,
    require_uuid,
    utc_now,
)


@dataclass
class ReportCorrection:
    """Une correction humaine apportée au rapport généré par l'IA.

    error_type : H=hallucination, S=sévérité, F=action non faite présentée comme
    faite, O=omission, P=preuve absente/fausse, R=remédiation inadaptée.
    """

    intervention_id: str
    section: str
    ai_text: str
    error_type: str
    correction: str
    evidence_ref: str | None = None
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=utc_now)

    ERROR_TYPES: ClassVar[tuple[str, ...]] = ("H", "S", "F", "O", "P", "R")

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Valide l'objet ; à rappeler avant toute écriture (les attributs sont mutables)."""
        require_uuid(self.id, "id")
        require_uuid(self.intervention_id, "intervention_id")
        require_non_empty(self.section, "section")
        require_non_empty(self.ai_text, "ai_text")
        require_choice(self.error_type, self.ERROR_TYPES, "error_type")
        require_non_empty(self.correction, "correction")
