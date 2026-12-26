"""Repository des lots d'import (M2) : journal immuable des tentatives d'import."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from database.connection import Database
from models.import_batch import ImportBatch

COLUMNS = (
    "id", "intervention_id", "file_name", "file_sha256", "file_size", "format",
    "imported_by", "status", "total_rows", "inserted_count", "duplicate_count",
    "error_count", "errors", "started_at", "finished_at", "created_at",
)
_SELECT = f"SELECT {', '.join(COLUMNS)} FROM import_batches"


class ImportBatchRepository:
    """Accès à « import_batches ». Ajout et lecture seulement (lignes immuables)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    @contextmanager
    def _reader(self, conn: sqlite3.Connection | None) -> Iterator[sqlite3.Connection]:
        if conn is not None:
            yield conn
        else:
            with self._db.connection() as own:
                yield own

    def add(self, batch: ImportBatch, conn: sqlite3.Connection | None = None) -> ImportBatch:
        batch.validate()
        sql = (
            f"INSERT INTO import_batches ({', '.join(COLUMNS)}) "
            f"VALUES ({', '.join('?' for _ in COLUMNS)})"
        )
        params = tuple(getattr(batch, c) for c in COLUMNS)
        if conn is not None:
            conn.execute(sql, params)
        else:
            with self._db.transaction() as own:
                own.execute(sql, params)
        return batch

    def get_by_id(self, batch_id: str) -> ImportBatch | None:
        with self._db.connection() as conn:
            row = conn.execute(f"{_SELECT} WHERE id = ?", (batch_id,)).fetchone()
        return self._from_row(row) if row is not None else None

    def list(self, intervention_id: str | None = None, limit: int = 200) -> list[ImportBatch]:
        """Lots d'import, le plus récent d'abord."""
        sql = _SELECT
        params: list = []
        if intervention_id is not None:
            sql += " WHERE intervention_id = ?"
            params.append(intervention_id)
        sql += " ORDER BY started_at DESC, created_at DESC, id DESC LIMIT ?"
        params.append(int(limit))
        with self._db.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._from_row(r) for r in rows]

    def find_by_file_sha256(
        self, intervention_id: str, file_sha256: str, conn: sqlite3.Connection | None = None
    ) -> list[ImportBatch]:
        """Imports antérieurs du même fichier (même contenu) dans l'intervention."""
        with self._reader(conn) as c:
            rows = c.execute(
                f"{_SELECT} WHERE intervention_id = ? AND file_sha256 = ? ORDER BY started_at",
                (intervention_id, file_sha256),
            ).fetchall()
        return [self._from_row(r) for r in rows]

    @staticmethod
    def _from_row(row: sqlite3.Row) -> ImportBatch:
        return ImportBatch(**{c: row[c] for c in COLUMNS})
