"""Modèle : ImportBatch (une tentative d'import de fichier d'événements — journal d'audit)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import ClassVar

from models.common import (
    new_id,
    require,
    require_choice,
    require_non_empty,
    require_sha256,
    require_utc_timestamp,
    require_uuid,
    utc_now,
)


@dataclass
class ImportBatch:
    """Trace d'un import : quel fichier (nom, SHA-256, taille), par qui, quand,
    avec quel résultat. Les lignes sont immuables en base (triggers)."""

    intervention_id: str
    file_name: str
    file_sha256: str
    file_size: int
    format: str
    imported_by: str
    status: str
    started_at: str
    finished_at: str
    total_rows: int = 0
    inserted_count: int = 0
    duplicate_count: int = 0
    error_count: int = 0
    errors: str | None = None  # JSON : liste d'objets {row, field, message}
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=utc_now)

    FORMATS: ClassVar[tuple[str, ...]] = ("json", "csv")
    STATUSES: ClassVar[tuple[str, ...]] = ("completed", "completed_with_errors", "failed")

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        require_uuid(self.id, "id")
        require_uuid(self.intervention_id, "intervention_id")
        require_non_empty(self.file_name, "file_name")
        require_sha256(self.file_sha256, "file_sha256")
        require_choice(self.format, self.FORMATS, "format")
        require_non_empty(self.imported_by, "imported_by")
        require_choice(self.status, self.STATUSES, "status")
        require_utc_timestamp(self.started_at, "started_at")
        require_utc_timestamp(self.finished_at, "finished_at")
        for name in ("file_size", "total_rows", "inserted_count", "duplicate_count", "error_count"):
            value = getattr(self, name)
            require(
                isinstance(value, int) and not isinstance(value, bool) and value >= 0,
                f"Le champ '{name}' doit être un entier >= 0.",
            )
        require(
            self.inserted_count + self.duplicate_count + self.error_count == self.total_rows,
            "Les compteurs (insérés + doublons + erreurs) doivent égaler total_rows.",
        )
        if self.errors is not None:
            try:
                require(isinstance(json.loads(self.errors), list), "'errors' doit être une liste JSON.")
            except json.JSONDecodeError:
                raise ValueError("Le champ 'errors' doit être du JSON valide.") from None

    @property
    def error_list(self) -> list[dict]:
        return json.loads(self.errors) if self.errors else []
