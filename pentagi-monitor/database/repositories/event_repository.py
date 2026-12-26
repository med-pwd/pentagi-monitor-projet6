"""Repository des événements (M2) : création, lecture, recherche, dédoublonnage.

* SQL 100 % paramétré : les valeurs passent par des « ? » ; seuls des
  fragments FIXES (noms de colonnes constants, nombre de « ? ») sont assemblés,
  après validation des filtres par liste blanche.
* Pas de méthode update/delete : un événement est une trace d'audit. Depuis
  la migration 0004 (D3), la base elle-même refuse UPDATE, DELETE et toute
  insertion en conflit (REPLACE / UPSERT), même en SQL direct.
* Chaque méthode accepte une connexion facultative pour participer à une
  transaction englobante (import par lot).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

from database.connection import Database
from database.errors import DuplicateEventError, InterventionNotFoundError
from models.common import require_utc_timestamp
from models.event import Event

COLUMNS = (
    "id", "intervention_id", "external_id", "source", "ts_utc", "type", "status",
    "actor", "description", "raw", "content_hash", "import_batch_id", "import_row",
    "created_at",
)
_SELECT = f"SELECT {', '.join(COLUMNS)} FROM events"
# Ordre chronologique robuste même si des horodatages anciens ont une autre
# précision (julianday compare les instants, pas le texte).
_ORDER = " ORDER BY julianday(ts_utc) {direction}, created_at {direction}, id {direction}"
MAX_LIMIT = 10_000


@dataclass(frozen=True)
class EventFilter:
    """Critères de recherche (tous facultatifs, combinés par ET)."""

    intervention_id: str | None = None
    types: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    origin: str | None = None  # "manual" | "import"
    start: str | None = None  # UTC ISO 8601, borne incluse
    end: str | None = None  # UTC ISO 8601, borne incluse
    import_batch_id: str | None = None
    text: str | None = None  # recherche dans description et actor
    limit: int | None = 1000
    offset: int = 0
    newest_first: bool = False

    def validate(self) -> None:
        for values, allowed, name in (
            (self.types, Event.TYPES, "types"),
            (self.statuses, Event.STATUSES, "statuses"),
            (self.sources, Event.SOURCES, "sources"),
        ):
            unknown = set(values) - set(allowed)
            if unknown:
                raise ValueError(f"Filtre '{name}' invalide : {sorted(unknown)}")
        if self.origin not in (None, "manual", "import"):
            raise ValueError(f"Filtre 'origin' invalide : {self.origin!r}")
        for name in ("start", "end"):
            value = getattr(self, name)
            if value is not None:
                require_utc_timestamp(value, name)
        if self.start and self.end and self.start > self.end:
            raise ValueError("La borne 'start' est postérieure à 'end'.")
        if self.limit is not None and not (1 <= self.limit <= MAX_LIMIT):
            raise ValueError(f"'limit' doit être compris entre 1 et {MAX_LIMIT}.")
        if self.offset < 0:
            raise ValueError("'offset' doit être positif.")


def _placeholders(count: int) -> str:
    return ", ".join("?" for _ in range(count))


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_where(criteria: EventFilter) -> tuple[str, list]:
    """Clause WHERE + paramètres. Fragments fixes uniquement, valeurs en paramètres."""
    criteria.validate()
    clauses: list[str] = []
    params: list = []
    if criteria.intervention_id is not None:
        clauses.append("intervention_id = ?")
        params.append(criteria.intervention_id)
    for column, values in (("type", criteria.types), ("status", criteria.statuses),
                           ("source", criteria.sources)):
        if values:
            clauses.append(f"{column} IN ({_placeholders(len(values))})")
            params.extend(values)
    if criteria.origin == "manual":
        clauses.append("import_batch_id IS NULL")
    elif criteria.origin == "import":
        clauses.append("import_batch_id IS NOT NULL")
    if criteria.start is not None:
        clauses.append("julianday(ts_utc) >= julianday(?)")
        params.append(criteria.start.replace("Z", "+00:00"))
    if criteria.end is not None:
        clauses.append("julianday(ts_utc) <= julianday(?)")
        params.append(criteria.end.replace("Z", "+00:00"))
    if criteria.import_batch_id is not None:
        clauses.append("import_batch_id = ?")
        params.append(criteria.import_batch_id)
    if criteria.text:
        pattern = f"%{_escape_like(criteria.text.strip())}%"
        clauses.append("(description LIKE ? ESCAPE '\\' OR actor LIKE ? ESCAPE '\\')")
        params.extend([pattern, pattern])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


class EventRepository:
    """Accès aux données de la table « events »."""

    def __init__(self, db: Database) -> None:
        self._db = db

    @contextmanager
    def _reader(self, conn: sqlite3.Connection | None) -> Iterator[sqlite3.Connection]:
        if conn is not None:
            yield conn
        else:
            with self._db.connection() as own:
                yield own

    # -- écriture -------------------------------------------------------------------

    def add(self, event: Event, conn: sqlite3.Connection | None = None) -> Event:
        """Insère un événement (revalidé). Traduit les violations d'unicité / de FK."""
        event.validate()
        sql = (
            f"INSERT INTO events ({', '.join(COLUMNS)}) "
            f"VALUES ({_placeholders(len(COLUMNS))})"
        )
        params = tuple(getattr(event, column) for column in COLUMNS)
        try:
            if conn is not None:
                conn.execute(sql, params)
            else:
                with self._db.transaction() as own:
                    own.execute(sql, params)
        except sqlite3.IntegrityError as exc:
            raise self._translate(exc, event) from exc
        return event

    def _translate(self, exc: sqlite3.IntegrityError, event: Event) -> Exception:
        message = str(exc)
        if "events.external_id" in message:
            existing = self.find_by_external_id(event.intervention_id, event.external_id or "")
            return DuplicateEventError(
                f"external_id déjà présent dans l'intervention : {event.external_id}",
                existing.id if existing else None,
            )
        if "events.content_hash" in message:
            return DuplicateEventError("Événement identique déjà enregistré (même contenu).")
        if "events.id" in message:
            return DuplicateEventError(f"Identifiant d'événement déjà présent : {event.id}", event.id)
        if "events.import_row" in message:
            return DuplicateEventError(
                f"Ligne {event.import_row} du lot {event.import_batch_id} déjà importée.")
        if "FOREIGN KEY" in message and not self._intervention_exists(event.intervention_id):
            return InterventionNotFoundError(event.intervention_id)
        return exc

    def _intervention_exists(self, intervention_id: str) -> bool:
        with self._db.connection() as conn:
            return conn.execute(
                "SELECT 1 FROM interventions WHERE id = ?", (intervention_id,)
            ).fetchone() is not None

    # -- lecture ----------------------------------------------------------------------

    def get_by_id(self, event_id: str, conn: sqlite3.Connection | None = None) -> Event | None:
        with self._reader(conn) as c:
            row = c.execute(f"{_SELECT} WHERE id = ?", (event_id,)).fetchone()
        return self._from_row(row) if row is not None else None

    def search(self, criteria: EventFilter) -> list[Event]:
        where, params = build_where(criteria)
        sql = _SELECT + where + _ORDER.format(direction="DESC" if criteria.newest_first else "ASC")
        if criteria.limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params += [criteria.limit, criteria.offset]
        with self._db.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._from_row(r) for r in rows]

    def count(self, criteria: EventFilter) -> int:
        where, params = build_where(criteria)
        with self._db.connection() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM events{where}", params).fetchone()[0]

    def list_by_intervention(self, intervention_id: str) -> list[Event]:
        """Tous les événements d'une intervention, ordre chronologique."""
        return self.search(EventFilter(intervention_id=intervention_id, limit=None))

    def list_by_batch(self, import_batch_id: str) -> list[Event]:
        return self.search(EventFilter(import_batch_id=import_batch_id, limit=None))

    def find_by_external_id(
        self, intervention_id: str, external_id: str, conn: sqlite3.Connection | None = None
    ) -> Event | None:
        with self._reader(conn) as c:
            row = c.execute(
                f"{_SELECT} WHERE intervention_id = ? AND external_id = ?",
                (intervention_id, external_id),
            ).fetchone()
        return self._from_row(row) if row is not None else None

    def find_by_content(
        self,
        intervention_id: str,
        content_hash: str,
        *,
        ts_utc: str,
        type_: str,
        actor: str,
        description: str,
        conn: sqlite3.Connection | None = None,
    ) -> Event | None:
        """Doublon de contenu : même empreinte, ou — pour les événements antérieurs
        à la migration 0003 (sans empreinte) — mêmes instant, type, acteur, description."""
        with self._reader(conn) as c:
            row = c.execute(
                f"{_SELECT} WHERE intervention_id = ? AND ("
                " content_hash = ?"
                " OR (content_hash IS NULL AND julianday(ts_utc) = julianday(?)"
                "     AND type = ? AND actor = ? AND description = ?)"
                ") LIMIT 1",
                (intervention_id, content_hash, ts_utc.replace("Z", "+00:00"),
                 type_, actor, description),
            ).fetchone()
        return self._from_row(row) if row is not None else None

    # -- conversion --------------------------------------------------------------------

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Event:
        return Event(**{column: row[column] for column in COLUMNS})
