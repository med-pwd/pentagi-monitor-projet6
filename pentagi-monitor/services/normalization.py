"""Normalisation des événements (M2) : dates UTC, valeurs contrôlées, empreinte.

Module PUR (aucun accès base) : il transforme un enregistrement brut (saisie
manuelle, ligne JSON ou CSV) en valeurs conformes au contrat, ou lève
``EventValidationError`` avec la liste de TOUTES les erreurs de champ.

Aucune hypothèse sur un format natif PentAGI : seules les clés du contrat
interne sont reconnues ; les autres sont conservées dans ``raw``.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

from models.event import EXTERNAL_ID_MAX_LENGTH, Event

# Tolérance d'horloge pour les horodatages dans le futur.
FUTURE_TOLERANCE = timedelta(minutes=5)
DESCRIPTION_MAX_LENGTH = 10_000
ACTOR_MAX_LENGTH = 256
RAW_MAX_BYTES = 1_000_000

# Clés reconnues du contrat d'import (architecture-monitor.html, § 03) + status.
CONTRACT_FIELDS = (
    "external_id", "intervention_id", "source", "ts_utc", "type",
    "status", "actor", "description", "raw",
)

# Valeurs de statut acceptées : canoniques + libellés du journal des actions
# (livrables/journal-actions.md, colonne « Résultat » : succès / échec /
# partiel ; « bloqué » pour l'action refusée). Aucun autre synonyme supposé.
STATUS_ALIASES = {
    "success": "success", "succès": "success", "succes": "success",
    "failure": "failure", "échec": "failure", "echec": "failure",
    "partial": "partial", "partiel": "partial",
    "blocked": "blocked", "bloqué": "blocked", "bloque": "blocked",
    "unknown": "unknown",
}


@dataclass(frozen=True)
class FieldError:
    field: str
    message: str

    def as_dict(self, row: int | None = None) -> dict:
        data = {"field": self.field, "message": self.message}
        if row is not None:
            data = {"row": row, **data}
        return data


class EventValidationError(ValueError):
    """Un enregistrement d'événement est invalide (toutes les erreurs sont listées)."""

    def __init__(self, errors: list[FieldError]) -> None:
        self.errors = errors
        super().__init__("; ".join(f"{e.field} : {e.message}" for e in errors))


@dataclass(frozen=True)
class NormalizedEvent:
    """Valeurs normalisées, prêtes à devenir un ``Event``."""

    source: str
    ts_utc: str
    type: str
    status: str
    actor: str
    description: str
    external_id: str | None
    raw: str | None
    content_hash: str


# -- dates ---------------------------------------------------------------------------


def format_utc(moment: datetime) -> str:
    """datetime conscient du fuseau -> « YYYY-MM-DDTHH:MM:SS.mmmZ » (largeur fixe,
    donc l'ordre alphabétique est l'ordre chronologique)."""
    utc = moment.astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"


def normalize_timestamp(
    value: Any,
    *,
    now: datetime | None = None,
    allow_future: bool = False,
) -> str:
    """Normalise un horodatage ISO 8601 vers l'UTC canonique.

    Refuse : valeur absente ou non textuelle, format invalide, horodatage SANS
    fuseau (ambigu : on ne suppose pas qu'il est en UTC) et, sauf
    ``allow_future``, un horodatage postérieur à maintenant + 5 minutes.
    """
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        if text[-1] in "zZ":
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            raise ValueError(f"horodatage ISO 8601 invalide : {value!r}") from None
    else:
        raise ValueError(f"horodatage absent ou non textuel : {value!r}")

    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(
            f"horodatage sans fuseau horaire : {value!r} (ajoutez « Z » ou un décalage "
            "explicite, ex. +02:00)"
        )
    if not allow_future:
        reference = now or datetime.now(timezone.utc)
        if moment > reference + FUTURE_TOLERANCE:
            raise ValueError(f"horodatage dans le futur : {value!r}")
    return format_utc(moment)


# -- valeurs contrôlées --------------------------------------------------------------------


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"valeur textuelle attendue, reçu {type(value).__name__}")
    text = str(value).strip()
    return text or None


def normalize_choice(value: Any, allowed: tuple[str, ...], *, default: str | None = None) -> str:
    text = _text(value)
    if text is None:
        if default is not None:
            return default
        raise ValueError(f"valeur obligatoire, attendu l'une de {allowed}")
    lowered = text.lower()
    if lowered not in allowed:
        raise ValueError(f"valeur invalide {text!r}, attendu l'une de {allowed}")
    return lowered


def normalize_status(value: Any) -> str:
    text = _text(value)
    if text is None:
        return "unknown"
    status = STATUS_ALIASES.get(text.lower())
    if status is None:
        raise ValueError(
            f"statut invalide {text!r}, attendu l'une de {Event.STATUSES} "
            "(ou succès / échec / partiel / bloqué)"
        )
    return status


def normalize_external_id(value: Any) -> str | None:
    text = _text(value)
    if text is not None and len(text) > EXTERNAL_ID_MAX_LENGTH:
        raise ValueError(f"external_id trop long (> {EXTERNAL_ID_MAX_LENGTH} caractères)")
    return text


def _bounded_text(value: Any, max_length: int) -> str:
    text = _text(value)
    if text is None:
        raise ValueError("valeur obligatoire et non vide")
    if len(text) > max_length:
        raise ValueError(f"trop long (> {max_length} caractères)")
    return text


def canonical_json(data: Any) -> str:
    """JSON stable (clés triées), Unicode conservé : sert de « raw » et d'empreinte."""
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def compute_content_hash(ts_utc: str, type_: str, actor: str, description: str) -> str:
    """Empreinte de dédoublonnage : SHA-256 du contenu normalisé de l'événement.

    Exclut volontairement source, statut, external_id et raw : le même fait,
    importé depuis deux exports différents, est reconnu comme doublon.
    """
    payload = canonical_json([ts_utc, type_, actor, description])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# -- enregistrement complet ----------------------------------------------------------------


def normalize_event_record(
    record: Mapping[str, Any],
    *,
    default_source: str | None = None,
    now: datetime | None = None,
    raw_original: Any = None,
) -> NormalizedEvent:
    """Normalise un enregistrement au contrat. Collecte toutes les erreurs.

    ``raw_original`` : l'enregistrement d'origine à conserver tel quel (par
    défaut ``record`` lui-même). Il est stocké en JSON canonique dans ``raw``.
    """
    if not isinstance(record, Mapping):
        raise EventValidationError([FieldError("(ligne)", "un objet JSON (clé -> valeur) est attendu")])

    errors: list[FieldError] = []
    values: dict[str, Any] = {}

    def attempt(field: str, func: Callable[[], Any]) -> None:
        try:
            values[field] = func()
        except ValueError as exc:
            errors.append(FieldError(field, str(exc)))

    attempt("source", lambda: normalize_choice(record.get("source"), Event.SOURCES, default=default_source))
    attempt("ts_utc", lambda: normalize_timestamp(record.get("ts_utc"), now=now))
    attempt("type", lambda: normalize_choice(record.get("type"), Event.TYPES))
    attempt("status", lambda: normalize_status(record.get("status")))
    attempt("actor", lambda: _bounded_text(record.get("actor"), ACTOR_MAX_LENGTH))
    attempt("description", lambda: _bounded_text(record.get("description"), DESCRIPTION_MAX_LENGTH))
    attempt("external_id", lambda: normalize_external_id(record.get("external_id")))

    original = record if raw_original is None else raw_original
    try:
        raw = canonical_json(original)
        if len(raw.encode("utf-8")) > RAW_MAX_BYTES:
            errors.append(FieldError("raw", f"enregistrement d'origine trop volumineux (> {RAW_MAX_BYTES} octets)"))
    except (TypeError, ValueError) as exc:
        errors.append(FieldError("raw", f"enregistrement d'origine non sérialisable : {exc}"))
        raw = None

    if errors:
        raise EventValidationError(errors)

    return NormalizedEvent(
        source=values["source"],
        ts_utc=values["ts_utc"],
        type=values["type"],
        status=values["status"],
        actor=values["actor"],
        description=values["description"],
        external_id=values["external_id"],
        raw=raw,
        content_hash=compute_content_hash(
            values["ts_utc"], values["type"], values["actor"], values["description"]
        ),
    )
