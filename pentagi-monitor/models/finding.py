"""Modèle : Finding (vulnérabilité / constat rattaché à une intervention)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from models.common import (
    new_id,
    require,
    require_choice,
    require_non_empty,
    require_optional_uuid,
    require_uuid,
    utc_now,
)


@dataclass
class Finding:
    """Un constat de sécurité. Peut référencer une preuve (evidence_id)."""

    intervention_id: str
    title: str
    severity: str
    service: str | None = None
    cvss: float | None = None
    status: str = "open"
    remediation: str | None = None
    evidence_id: str | None = None
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    SEVERITIES: ClassVar[tuple[str, ...]] = ("critical", "high", "medium", "low", "info")
    STATUSES: ClassVar[tuple[str, ...]] = ("open", "confirmed", "false_positive", "remediated")

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Valide l'objet ; à rappeler avant toute écriture (les attributs sont mutables)."""
        require_uuid(self.id, "id")
        require_uuid(self.intervention_id, "intervention_id")
        require_optional_uuid(self.evidence_id, "evidence_id")
        require_non_empty(self.title, "title")
        require_choice(self.severity, self.SEVERITIES, "severity")
        require_choice(self.status, self.STATUSES, "status")
        if self.cvss is not None:
            require(0.0 <= float(self.cvss) <= 10.0, "Le champ 'cvss' doit être compris entre 0.0 et 10.0.")

    def touch(self) -> None:
        """Met à jour l'horodatage de dernière modification."""
        self.updated_at = utc_now()
