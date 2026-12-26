"""Modèle : Intervention (une expérimentation supervisée sur une cible autorisée)."""
from __future__ import annotations

import ipaddress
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
class Intervention:
    """Une intervention de pentest supervisée, menée dans le laboratoire isolé."""

    title: str
    target_ip: str
    operator: str
    agent: str = "PentAGI"
    llm: str = "Gemini"
    status: str = "planned"
    started_at: str | None = None
    ended_at: str | None = None
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    STATUSES: ClassVar[tuple[str, ...]] = ("planned", "running", "completed", "aborted")

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Valide l'objet ; à rappeler avant toute écriture (les attributs sont mutables)."""
        require_uuid(self.id, "id")
        require_non_empty(self.title, "title")
        require_non_empty(self.target_ip, "target_ip")
        try:
            ipaddress.ip_address(str(self.target_ip).strip())
        except ValueError:
            raise ValueError(f"Le champ 'target_ip' doit être une adresse IP valide, reçu {self.target_ip!r}.") from None
        require_non_empty(self.operator, "operator")
        require_choice(self.status, self.STATUSES, "status")

    def touch(self) -> None:
        """Met à jour l'horodatage de dernière modification."""
        self.updated_at = utc_now()
