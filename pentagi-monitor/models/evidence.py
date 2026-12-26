"""Modèle : Evidence (preuve numérique — métadonnées + empreinte SHA-256)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from models.common import new_id, require, require_non_empty, require_uuid, utc_now

_HEX = set("0123456789abcdefABCDEF")
REFERENCE_RE = re.compile(r"^P-\d{2,10}$")


@dataclass
class Evidence:
    """Preuve collectée. Le FICHIER est stocké hors base (coffre de preuves) ;
    SQLite ne garde que ses métadonnées, sa provenance et son empreinte SHA-256.

    ``reference`` : identifiant lisible (P-01, P-02…) unique par intervention,
    celui du registre de la chaîne de conservation (livrable 2).
    ``file_path`` : chemin RELATIF au coffre de preuves pour les preuves
    enregistrées par l'application (M4).
    """

    intervention_id: str
    description: str
    source_ref: str
    collected_at: str
    sha256: str
    file_path: str
    collected_by: str
    mime: str | None = None
    verified: bool = False
    reference: str | None = None
    original_name: str | None = None
    file_size: int | None = None
    tool: str | None = None
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Valide l'objet ; à rappeler avant toute écriture (les attributs sont mutables)."""
        require_uuid(self.id, "id")
        require_uuid(self.intervention_id, "intervention_id")
        require_non_empty(self.description, "description")
        require_non_empty(self.source_ref, "source_ref")
        require_non_empty(self.collected_at, "collected_at")
        require_non_empty(self.sha256, "sha256")
        require(
            len(self.sha256) == 64 and all(c in _HEX for c in self.sha256),
            "Le champ 'sha256' doit être une empreinte hexadécimale de 64 caractères.",
        )
        require_non_empty(self.file_path, "file_path")
        require_non_empty(self.collected_by, "collected_by")
        if self.reference is not None:
            require(
                isinstance(self.reference, str) and bool(REFERENCE_RE.match(self.reference)),
                f"Le champ 'reference' doit avoir la forme P-01, reçu {self.reference!r}.",
            )
        if self.file_size is not None:
            require(
                isinstance(self.file_size, int) and not isinstance(self.file_size, bool)
                and self.file_size >= 0,
                "Le champ 'file_size' doit être un entier >= 0.",
            )
