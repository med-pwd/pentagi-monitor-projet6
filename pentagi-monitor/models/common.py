"""Utilitaires partagés par les modèles : identifiants, horodatage UTC, validations."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterable


def new_id() -> str:
    """Retourne un identifiant unique (UUID4) sous forme de chaîne."""
    return str(uuid.uuid4())


def utc_now() -> str:
    """Horodatage courant en UTC, format ISO 8601 (précision seconde)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def require(condition: bool, message: str) -> None:
    """Lève ValueError si la condition n'est pas vérifiée."""
    if not condition:
        raise ValueError(message)


def require_non_empty(value: object, field: str) -> None:
    """Vérifie qu'une valeur texte est présente et non vide."""
    if value is None or not str(value).strip():
        raise ValueError(f"Le champ '{field}' est obligatoire et ne peut pas être vide.")


def require_uuid(value: object, field: str) -> None:
    """Vérifie qu'une valeur est un UUID canonique (minuscules, 36 caractères, tirets)."""
    if not isinstance(value, str):
        raise ValueError(f"Le champ '{field}' doit être un UUID (chaîne), reçu {value!r}.")
    try:
        canonical = str(uuid.UUID(value))
    except ValueError:
        raise ValueError(f"Le champ '{field}' n'est pas un UUID valide : {value!r}.") from None
    if canonical != value:
        raise ValueError(
            f"Le champ '{field}' doit être un UUID canonique ({canonical!r}), reçu {value!r}."
        )


def require_utc_timestamp(value: object, field: str) -> None:
    """Vérifie un horodatage ISO 8601 explicitement en UTC (suffixe « Z »)."""
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError(
            f"Le champ '{field}' doit être un horodatage ISO 8601 UTC terminé par 'Z', "
            f"reçu {value!r}."
        )
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise ValueError(f"Le champ '{field}' n'est pas un horodatage valide : {value!r}.") from None


def require_sha256(value: object, field: str) -> None:
    """Vérifie une empreinte SHA-256 hexadécimale en minuscules (64 caractères)."""
    if not isinstance(value, str) or len(value) != 64 or any(c not in _HEX_LOWER for c in value):
        raise ValueError(f"Le champ '{field}' doit être un SHA-256 hexadécimal minuscule.")


_HEX_LOWER = frozenset("0123456789abcdef")


def require_optional_uuid(value: object, field: str) -> None:
    """Comme require_uuid, mais accepte None (référence facultative)."""
    if value is not None:
        require_uuid(value, field)


def require_choice(value: object, allowed: Iterable[str], field: str) -> None:
    """Vérifie qu'une valeur appartient à un ensemble autorisé (statuts, catégories…)."""
    allowed_t = tuple(allowed)
    if value not in allowed_t:
        raise ValueError(
            f"Valeur invalide pour '{field}' : {value!r}. Attendu l'une de {allowed_t}."
        )
