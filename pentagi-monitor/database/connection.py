"""Couche de connexion SQLite : WAL, clés étrangères, transactions, migrations.

Conçue pour Streamlit : AUCUNE connexion globale partagée entre les sessions.
Chaque opération ouvre une connexion courte via un context manager, puis la ferme.
Le schéma est géré par le moteur de migration (database/migrator.py).
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

from core.config import Settings, get_settings
from database.errors import DatabaseError

if TYPE_CHECKING:  # pragma: no cover
    from database.migrator import MigrationReport

__all__ = ["Database", "DatabaseError"]

WAL_SWITCH_TIMEOUT = 30.0  # secondes, aligné sur le timeout des connexions


class Database:
    """Fabrique de connexions SQLite correctement configurées."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        # S'assure que le dossier de la base existe.
        self._settings.db_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def db_path(self) -> Path:
        return self._settings.db_path

    def open_connection(self) -> sqlite3.Connection:
        """Ouvre une connexion configurée (WAL + clés étrangères). L'appelant la ferme."""
        conn = sqlite3.connect(
            str(self._settings.db_path),
            timeout=30.0,
            isolation_level=None,  # autocommit : les transactions sont explicites
        )
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            self._ensure_wal(conn)
            conn.execute("PRAGMA synchronous = NORMAL;")
        except BaseException:
            conn.close()
            raise
        return conn

    @staticmethod
    def _ensure_wal(conn: sqlite3.Connection) -> None:
        """Active le mode WAL (persistant) et vérifie qu'il est effectif.

        Basculer une base NEUVE en WAL exige un accès exclusif et SQLite
        n'applique pas le délai d'attente à ce PRAGMA : en cas d'accès
        concurrent, on réessaie jusqu'à WAL_SWITCH_TIMEOUT secondes.
        """
        mode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
        deadline = time.monotonic() + WAL_SWITCH_TIMEOUT
        while mode != "wal":
            try:
                mode = str(conn.execute("PRAGMA journal_mode = WAL;").fetchone()[0]).lower()
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc) or time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
                continue
            if mode != "wal":
                raise DatabaseError(f"Mode WAL refusé par SQLite (mode obtenu : {mode}).")

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Connexion courte, pour la lecture (ou des écritures auto-commit)."""
        conn = self.open_connection()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        """Transaction explicite : COMMIT au succès, ROLLBACK sur erreur.

        ``immediate=True`` prend le verrou d'écriture dès le début (BEGIN
        IMMEDIATE) : à utiliser pour « lire puis écrire » (ex. dédoublonnage à
        l'import), afin de sérialiser les écrivains concurrents.
        """
        conn = self.open_connection()
        try:
            conn.execute("BEGIN IMMEDIATE;" if immediate else "BEGIN;")
            try:
                yield conn
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise
        finally:
            conn.close()

    def initialize(self, *, allow_upgrade: bool = False) -> "MigrationReport":
        """Amène le schéma à la dernière version via les migrations numérotées.

        * Base neuve : créée automatiquement (migrations 1..N).
        * Base à jour : simple vérification de cohérence.
        * Base existante en retard : ``MigrationRequiredError`` sauf si
          ``allow_upgrade=True`` (sauvegarde vérifiée avant toute écriture).
        """
        from database.migrator import MigrationRunner

        return MigrationRunner(self).migrate(allow_upgrade=allow_upgrade)
