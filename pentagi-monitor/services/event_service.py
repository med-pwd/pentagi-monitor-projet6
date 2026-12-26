"""Service métier des événements (M2) : saisie manuelle, requêtes, provenance.

Règles :
* l'intervention doit exister avant toute écriture ;
* toute valeur passe par la normalisation (dates UTC, valeurs contrôlées) ;
* dédoublonnage : même ``external_id`` + même contenu -> doublon ; même
  ``external_id`` + contenu différent -> CONFLIT (jamais écrasé) ; sans
  ``external_id``, même empreinte de contenu -> doublon ;
* un événement n'est jamais modifié ni supprimé (trace d'audit).
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from database.connection import Database
from database.errors import (
    DuplicateEventError,
    ExternalIdConflictError,
    InterventionNotFoundError,
)
from database.repositories.event_repository import EventFilter, EventRepository
from database.repositories.import_batch_repository import ImportBatchRepository
from models.event import Event
from models.import_batch import ImportBatch
from services.normalization import NormalizedEvent, normalize_event_record, normalize_timestamp

Clock = Callable[[], datetime]


def _utc_clock() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class DuplicateCheck:
    """Résultat de la comparaison avec l'existant."""

    kind: str  # "new" | "duplicate" | "conflict"
    existing: Event | None = None
    reason: str = ""


def _same_content(existing: Event, normalized: NormalizedEvent) -> bool:
    if existing.content_hash is not None:
        return existing.content_hash == normalized.content_hash
    # Événement antérieur à la migration 0003 : comparaison champ à champ.
    try:
        existing_ts = normalize_timestamp(existing.ts_utc, allow_future=True)
    except ValueError:
        return False
    return (
        existing_ts == normalized.ts_utc
        and existing.type == normalized.type
        and existing.actor == normalized.actor
        and existing.description == normalized.description
    )


def check_duplicate(
    repository: EventRepository,
    intervention_id: str,
    normalized: NormalizedEvent,
    conn: sqlite3.Connection | None = None,
) -> DuplicateCheck:
    """Compare un événement normalisé à ceux déjà enregistrés dans l'intervention."""
    if normalized.external_id is not None:
        existing = repository.find_by_external_id(intervention_id, normalized.external_id, conn)
        if existing is not None:
            if _same_content(existing, normalized):
                return DuplicateCheck("duplicate", existing, "external_id déjà importé (contenu identique)")
            return DuplicateCheck(
                "conflict", existing,
                f"external_id {normalized.external_id!r} déjà utilisé par l'événement "
                f"{existing.id} avec un contenu différent",
            )
    existing = repository.find_by_content(
        intervention_id, normalized.content_hash,
        ts_utc=normalized.ts_utc, type_=normalized.type,
        actor=normalized.actor, description=normalized.description, conn=conn,
    )
    if existing is not None:
        return DuplicateCheck("duplicate", existing, "événement identique déjà enregistré (même contenu)")
    return DuplicateCheck("new")


@dataclass(frozen=True)
class Provenance:
    """D'où vient un événement, et ses données d'origine."""

    origin: str  # "manual" | "import"
    source: str
    created_at: str
    content_hash: str | None
    raw: Any
    import_row: int | None = None
    batch: ImportBatch | None = None

    @property
    def label(self) -> str:
        if self.origin == "import" and self.batch is not None:
            return (f"Import {self.batch.format.upper()} « {self.batch.file_name} », "
                    f"ligne {self.import_row}")
        if self.origin == "import":
            return f"Import (lot inconnu), ligne {self.import_row}"
        return "Saisie manuelle dans PentAGI Monitor"


class EventService:
    """Cas d'usage autour des événements."""

    def __init__(self, db: Database, *, clock: Clock | None = None) -> None:
        self._db = db
        self._clock = clock or _utc_clock
        self.events = EventRepository(db)
        self.batches = ImportBatchRepository(db)

    # -- écriture --------------------------------------------------------------------

    def create_manual_event(
        self,
        intervention_id: str,
        *,
        ts_utc: Any,
        type: str,
        actor: str,
        description: str,
        status: str | None = None,
        external_id: str | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> Event:
        """Enregistre un événement saisi par un humain (source = manual).

        Lève ``EventValidationError`` (données invalides),
        ``InterventionNotFoundError``, ``DuplicateEventError`` ou
        ``ExternalIdConflictError``.
        """
        record: dict[str, Any] = {
            "source": "manual",
            "ts_utc": ts_utc,
            "type": type,
            "actor": actor,
            "description": description,
            "status": status,
            "external_id": external_id,
        }
        if details is not None:
            record["details"] = dict(details)
        normalized = normalize_event_record(record, now=self._clock())

        with self._db.transaction(immediate=True) as conn:
            self._require_intervention(intervention_id, conn)
            check = check_duplicate(self.events, intervention_id, normalized, conn)
            if check.kind == "conflict":
                raise ExternalIdConflictError(check.reason, check.existing.id)
            if check.kind == "duplicate":
                raise DuplicateEventError(check.reason, check.existing.id)
            event = Event(
                intervention_id=intervention_id,
                source=normalized.source,
                ts_utc=normalized.ts_utc,
                type=normalized.type,
                status=normalized.status,
                actor=normalized.actor,
                description=normalized.description,
                external_id=normalized.external_id,
                raw=normalized.raw,
                content_hash=normalized.content_hash,
            )
            self.events.add(event, conn)
        return event

    # -- lecture ------------------------------------------------------------------------

    def get_event(self, event_id: str) -> Event | None:
        return self.events.get_by_id(event_id)

    def search(self, criteria: EventFilter) -> list[Event]:
        return self.events.search(criteria)

    def count(self, criteria: EventFilter) -> int:
        return self.events.count(criteria)

    def timeline(self, intervention_id: str) -> list[Event]:
        """Chronologie complète d'une intervention (ordre croissant)."""
        self._require_intervention(intervention_id)
        return self.events.list_by_intervention(intervention_id)

    def provenance(self, event: Event) -> Provenance:
        batch = self.batches.get_by_id(event.import_batch_id) if event.import_batch_id else None
        raw: Any = event.raw
        if raw is not None:
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                pass  # ancien contenu non JSON : restitué tel quel
        return Provenance(
            origin=event.origin,
            source=event.source,
            created_at=event.created_at,
            content_hash=event.content_hash,
            raw=raw,
            import_row=event.import_row,
            batch=batch,
        )

    # -- outils ---------------------------------------------------------------------------

    def _require_intervention(self, intervention_id: str, conn: sqlite3.Connection | None = None) -> None:
        sql = "SELECT 1 FROM interventions WHERE id = ?"
        if conn is not None:
            found = conn.execute(sql, (intervention_id,)).fetchone()
        else:
            with self._db.connection() as own:
                found = own.execute(sql, (intervention_id,)).fetchone()
        if found is None:
            raise InterventionNotFoundError(intervention_id)
