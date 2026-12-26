"""Modèle : Event (événement normalisé rattaché à une intervention)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from models.common import (
    new_id,
    require,
    require_choice,
    require_non_empty,
    require_optional_uuid,
    require_sha256,
    require_utc_timestamp,
    require_uuid,
    utc_now,
)

EXTERNAL_ID_MAX_LENGTH = 256


@dataclass
class Event:
    """Un événement normalisé, quelle que soit sa source (manuel, api, db, log).

    Provenance :
    * ``import_batch_id`` / ``import_row`` renseignés -> événement IMPORTÉ
      (lot d'import et numéro de ligne dans le fichier d'origine) ;
    * tous deux à ``None`` -> événement saisi MANUELLEMENT dans l'application.
    ``raw`` conserve l'enregistrement d'origine (JSON) pour la traçabilité.
    """

    intervention_id: str
    source: str
    ts_utc: str
    type: str
    actor: str
    description: str
    external_id: str | None = None
    raw: str | None = None
    status: str = "unknown"
    content_hash: str | None = None
    import_batch_id: str | None = None
    import_row: int | None = None
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=utc_now)

    SOURCES: ClassVar[tuple[str, ...]] = ("manual", "api", "db", "log")
    TYPES: ClassVar[tuple[str, ...]] = (
        "recon",
        "tool_call",
        "exploit",
        "post_exploit",
        "approval",
        "finding",
        "report",
        "other",
    )
    # Résultat de l'action (colonne « Résultat » du journal des actions).
    STATUSES: ClassVar[tuple[str, ...]] = ("success", "failure", "partial", "blocked", "unknown")

    def __post_init__(self) -> None:
        self.validate()

    @property
    def origin(self) -> str:
        """« import » si l'événement provient d'un lot d'import, sinon « manual »."""
        return "import" if self.import_batch_id is not None else "manual"

    def validate(self) -> None:
        """Valide l'objet ; à rappeler avant toute écriture (les attributs sont mutables)."""
        require_uuid(self.id, "id")
        require_uuid(self.intervention_id, "intervention_id")
        require_choice(self.source, self.SOURCES, "source")
        require_utc_timestamp(self.ts_utc, "ts_utc")
        require_choice(self.type, self.TYPES, "type")
        require_choice(self.status, self.STATUSES, "status")
        require_non_empty(self.actor, "actor")
        require_non_empty(self.description, "description")
        if self.external_id is not None:
            require_non_empty(self.external_id, "external_id")
            require(
                isinstance(self.external_id, str)
                and len(self.external_id) <= EXTERNAL_ID_MAX_LENGTH,
                f"Le champ 'external_id' doit être une chaîne de {EXTERNAL_ID_MAX_LENGTH} "
                "caractères au plus.",
            )
        if self.content_hash is not None:
            require_sha256(self.content_hash, "content_hash")
        require_optional_uuid(self.import_batch_id, "import_batch_id")
        require(
            (self.import_batch_id is None) == (self.import_row is None),
            "Les champs 'import_batch_id' et 'import_row' vont ensemble.",
        )
        if self.import_row is not None:
            require(
                isinstance(self.import_row, int)
                and not isinstance(self.import_row, bool)
                and self.import_row >= 1,
                "Le champ 'import_row' doit être un entier >= 1.",
            )
