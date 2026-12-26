"""Repository du journal de garde (custody_events) : ajout chaîné et lecture."""
from __future__ import annotations

import sqlite3

from database.connection import Database
from models.custody_event import CustodyEvent

COLUMNS = (
    "id", "evidence_id", "intervention_id", "seq", "action", "actor", "ts_utc", "holder",
    "sha256_observed", "details", "previous_hash", "entry_hash", "created_at",
)
_SELECT = f"SELECT {', '.join(COLUMNS)} FROM custody_events"


class CustodyRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def last_entry(self, evidence_id: str, conn: sqlite3.Connection) -> CustodyEvent | None:
        row = conn.execute(f"{_SELECT} WHERE evidence_id = ? ORDER BY seq DESC LIMIT 1",
                           (evidence_id,)).fetchone()
        return self._from_row(row) if row else None

    def append(self, conn: sqlite3.Connection, *, evidence_id: str, intervention_id: str,
               action: str, actor: str, ts_utc: str, holder: str | None = None,
               sha256_observed: str | None = None, details: str | None = None) -> CustodyEvent:
        """Ajoute une entrée chaînée. À appeler DANS une transaction BEGIN IMMEDIATE
        (lecture de la dernière entrée puis écriture, sans concurrence)."""
        previous = self.last_entry(evidence_id, conn)
        seq = previous.seq + 1 if previous else 1
        previous_hash = previous.entry_hash if previous else None
        entry_hash = CustodyEvent.compute_hash(
            previous_hash=previous_hash, evidence_id=evidence_id, intervention_id=intervention_id,
            seq=seq, action=action, actor=actor, ts_utc=ts_utc, holder=holder,
            sha256_observed=sha256_observed, details=details,
        )
        entry = CustodyEvent(
            evidence_id=evidence_id, intervention_id=intervention_id, seq=seq, action=action,
            actor=actor, ts_utc=ts_utc, holder=holder, sha256_observed=sha256_observed,
            details=details, previous_hash=previous_hash, entry_hash=entry_hash,
        )
        conn.execute(
            f"INSERT INTO custody_events ({', '.join(COLUMNS)}) "
            f"VALUES ({', '.join('?' for _ in COLUMNS)})",
            tuple(getattr(entry, c) for c in COLUMNS),
        )
        return entry

    def list_by_evidence(self, evidence_id: str) -> list[CustodyEvent]:
        with self._db.connection() as conn:
            rows = conn.execute(f"{_SELECT} WHERE evidence_id = ? ORDER BY seq", (evidence_id,)).fetchall()
        return [self._from_row(r) for r in rows]

    def list_by_intervention(self, intervention_id: str) -> list[CustodyEvent]:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"{_SELECT} WHERE intervention_id = ? ORDER BY ts_utc, evidence_id, seq",
                (intervention_id,)).fetchall()
        return [self._from_row(r) for r in rows]

    @staticmethod
    def _from_row(row: sqlite3.Row) -> CustodyEvent:
        return CustodyEvent(**{c: row[c] for c in COLUMNS})
