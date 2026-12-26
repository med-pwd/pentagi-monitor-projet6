"""Repositories des preuves (M4) : métadonnées, liens événements / constats.

SQL 100 % paramétré. Les métadonnées de provenance sont immuables en base
(triggers) : seule la marque ``verified`` et l'attribution unique d'une
``reference`` peuvent être écrites après l'insertion.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from database.connection import Database
from models.evidence import Evidence
from models.evidence_link import EvidenceEventLink, EvidenceFindingLink

EVIDENCE_COLUMNS = (
    "id", "intervention_id", "reference", "description", "source_ref", "collected_at",
    "sha256", "file_path", "original_name", "file_size", "mime", "tool", "collected_by",
    "verified", "created_at",
)
_SELECT = f"SELECT {', '.join(EVIDENCE_COLUMNS)} FROM evidences"


class _Base:
    def __init__(self, db: Database) -> None:
        self._db = db

    @contextmanager
    def _reader(self, conn: sqlite3.Connection | None) -> Iterator[sqlite3.Connection]:
        if conn is not None:
            yield conn
        else:
            with self._db.connection() as own:
                yield own


class EvidenceRepository(_Base):
    """Accès à la table « evidences » (pas de suppression : interdite en base)."""

    def add(self, evidence: Evidence, conn: sqlite3.Connection) -> Evidence:
        evidence.validate()
        params = tuple(
            int(bool(evidence.verified)) if c == "verified" else getattr(evidence, c)
            for c in EVIDENCE_COLUMNS
        )
        conn.execute(
            f"INSERT INTO evidences ({', '.join(EVIDENCE_COLUMNS)}) "
            f"VALUES ({', '.join('?' for _ in EVIDENCE_COLUMNS)})",
            params,
        )
        return evidence

    def set_verified(self, evidence_id: str, verified: bool, conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE evidences SET verified = ? WHERE id = ?", (int(verified), evidence_id))

    def get_by_id(self, evidence_id: str, conn: sqlite3.Connection | None = None) -> Evidence | None:
        with self._reader(conn) as c:
            row = c.execute(f"{_SELECT} WHERE id = ?", (evidence_id,)).fetchone()
        return self._from_row(row) if row else None

    def get_by_reference(self, intervention_id: str, reference: str,
                         conn: sqlite3.Connection | None = None) -> Evidence | None:
        with self._reader(conn) as c:
            row = c.execute(f"{_SELECT} WHERE intervention_id = ? AND reference = ?",
                            (intervention_id, reference)).fetchone()
        return self._from_row(row) if row else None

    def find_by_sha256(self, intervention_id: str, sha256: str,
                       conn: sqlite3.Connection | None = None) -> Evidence | None:
        with self._reader(conn) as c:
            row = c.execute(f"{_SELECT} WHERE intervention_id = ? AND lower(sha256) = ?",
                            (intervention_id, sha256.lower())).fetchone()
        return self._from_row(row) if row else None

    def list_by_intervention(self, intervention_id: str) -> list[Evidence]:
        """Preuves d'une intervention : références P-xx dans l'ordre, puis les autres."""
        with self._db.connection() as conn:
            rows = conn.execute(
                f"{_SELECT} WHERE intervention_id = ? ORDER BY reference IS NULL, "
                "CAST(substr(reference, 3) AS INTEGER), created_at, id",
                (intervention_id,),
            ).fetchall()
        return [self._from_row(r) for r in rows]

    def next_reference(self, intervention_id: str, conn: sqlite3.Connection) -> str:
        """Prochaine référence libre (P-01, P-02…) — à appeler sous BEGIN IMMEDIATE."""
        row = conn.execute(
            "SELECT MAX(CAST(substr(reference, 3) AS INTEGER)) FROM evidences "
            "WHERE intervention_id = ? AND reference IS NOT NULL",
            (intervention_id,),
        ).fetchone()
        return f"P-{(row[0] or 0) + 1:02d}"

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Evidence:
        data = {c: row[c] for c in EVIDENCE_COLUMNS}
        data["verified"] = bool(data["verified"])
        return Evidence(**data)


class EvidenceLinkRepository(_Base):
    """Liens preuve <-> événement / constat (append-only en base)."""

    def add_event_link(self, link: EvidenceEventLink, conn: sqlite3.Connection) -> EvidenceEventLink:
        link.validate()
        conn.execute(
            "INSERT INTO evidence_event_links "
            "(evidence_id, event_id, intervention_id, linked_by, linked_at, reason) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (link.evidence_id, link.event_id, link.intervention_id, link.linked_by,
             link.linked_at, link.reason),
        )
        return link

    def add_finding_link(self, link: EvidenceFindingLink, conn: sqlite3.Connection) -> EvidenceFindingLink:
        link.validate()
        conn.execute(
            "INSERT INTO evidence_finding_links "
            "(evidence_id, finding_id, intervention_id, linked_by, linked_at, reason) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (link.evidence_id, link.finding_id, link.intervention_id, link.linked_by,
             link.linked_at, link.reason),
        )
        return link

    def event_link_exists(self, evidence_id: str, event_id: str, conn: sqlite3.Connection | None = None) -> bool:
        with self._reader(conn) as c:
            return c.execute("SELECT 1 FROM evidence_event_links WHERE evidence_id = ? AND event_id = ?",
                             (evidence_id, event_id)).fetchone() is not None

    def finding_link_exists(self, evidence_id: str, finding_id: str,
                            conn: sqlite3.Connection | None = None) -> bool:
        with self._reader(conn) as c:
            return c.execute(
                "SELECT 1 FROM evidence_finding_links WHERE evidence_id = ? AND finding_id = ?",
                (evidence_id, finding_id)).fetchone() is not None

    def events_for_evidence(self, evidence_id: str) -> list[EvidenceEventLink]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT evidence_id, event_id, intervention_id, linked_by, linked_at, reason "
                "FROM evidence_event_links WHERE evidence_id = ? ORDER BY linked_at, event_id",
                (evidence_id,)).fetchall()
        return [EvidenceEventLink(**dict(r)) for r in rows]

    def evidences_for_event(self, event_id: str) -> list[EvidenceEventLink]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT evidence_id, event_id, intervention_id, linked_by, linked_at, reason "
                "FROM evidence_event_links WHERE event_id = ? ORDER BY linked_at, evidence_id",
                (event_id,)).fetchall()
        return [EvidenceEventLink(**dict(r)) for r in rows]

    def findings_for_evidence(self, evidence_id: str) -> list[EvidenceFindingLink]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT evidence_id, finding_id, intervention_id, linked_by, linked_at, reason "
                "FROM evidence_finding_links WHERE evidence_id = ? ORDER BY linked_at, finding_id",
                (evidence_id,)).fetchall()
        return [EvidenceFindingLink(**dict(r)) for r in rows]
