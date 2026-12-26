"""Repository des décisions humaines (M5). Append-only : ajout et lecture seulement."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from database.connection import Database
from models.approval import Approval

COLUMNS = (
    "id", "intervention_id", "event_id", "proposed_action", "decision", "decided_by",
    "decided_at", "reason", "supersedes_id", "correction_reason", "created_at",
)
_SELECT = f"SELECT {', '.join(COLUMNS)} FROM approvals"
# Une décision est « en vigueur » si aucune autre ne la remplace.
_EFFECTIVE = "id NOT IN (SELECT supersedes_id FROM approvals WHERE supersedes_id IS NOT NULL)"
_ORDER = " ORDER BY julianday(decided_at), created_at, id"


class ApprovalRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    @contextmanager
    def _reader(self, conn: sqlite3.Connection | None) -> Iterator[sqlite3.Connection]:
        if conn is not None:
            yield conn
        else:
            with self._db.connection() as own:
                yield own

    def add(self, approval: Approval, conn: sqlite3.Connection) -> Approval:
        approval.validate()
        conn.execute(
            f"INSERT INTO approvals ({', '.join(COLUMNS)}) VALUES ({', '.join('?' for _ in COLUMNS)})",
            tuple(getattr(approval, c) for c in COLUMNS),
        )
        return approval

    def get_by_id(self, approval_id: str, conn: sqlite3.Connection | None = None) -> Approval | None:
        with self._reader(conn) as c:
            row = c.execute(f"{_SELECT} WHERE id = ?", (approval_id,)).fetchone()
        return self._from_row(row) if row else None

    def superseded_by(self, approval_id: str, conn: sqlite3.Connection | None = None) -> Approval | None:
        """La décision qui remplace ``approval_id`` (au plus une)."""
        with self._reader(conn) as c:
            row = c.execute(f"{_SELECT} WHERE supersedes_id = ?", (approval_id,)).fetchone()
        return self._from_row(row) if row else None

    def effective_for_event(self, event_id: str, conn: sqlite3.Connection | None = None) -> Approval | None:
        with self._reader(conn) as c:
            row = c.execute(f"{_SELECT} WHERE event_id = ? AND {_EFFECTIVE}", (event_id,)).fetchone()
        return self._from_row(row) if row else None

    def list_by_intervention(self, intervention_id: str, *, effective_only: bool = True) -> list[Approval]:
        sql = f"{_SELECT} WHERE intervention_id = ?"
        if effective_only:
            sql += f" AND {_EFFECTIVE}"
        with self._db.connection() as conn:
            rows = conn.execute(sql + _ORDER, (intervention_id,)).fetchall()
        return [self._from_row(r) for r in rows]

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Approval:
        return Approval(**{c: row[c] for c in COLUMNS})
