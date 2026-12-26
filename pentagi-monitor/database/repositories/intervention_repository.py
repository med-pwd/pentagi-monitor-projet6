"""Repository des interventions : CRUD en SQL paramétré.

Ne contient aucune logique d'interface Streamlit et s'appuie uniquement sur la
couche de connexion. Toutes les valeurs passent par des requêtes paramétrées.
"""
from __future__ import annotations

import sqlite3

from database.connection import Database
from database.errors import InterventionHasDependentsError
from models.common import utc_now
from models.intervention import Intervention

# Tables qui référencent une intervention (ON DELETE RESTRICT, migration 0002).
DEPENDENT_TABLES: tuple[str, ...] = (
    "events", "approvals", "evidences", "findings", "evaluations", "report_corrections",
    "import_batches", "custody_events", "evidence_event_links", "evidence_finding_links",
)


class InterventionRepository:
    """Accès aux données de la table « interventions »."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def create(self, intervention: Intervention) -> Intervention:
        """Insère une nouvelle intervention et la retourne (revalidée avant écriture)."""
        intervention.validate()
        sql = (
            "INSERT INTO interventions "
            "(id, title, target_ip, operator, agent, llm, status, "
            " started_at, ended_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        with self._db.transaction() as conn:
            conn.execute(sql, self._to_params(intervention))
        return intervention

    def get_by_id(self, intervention_id: str) -> Intervention | None:
        """Retourne l'intervention correspondante, ou None si absente."""
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM interventions WHERE id = ?",
                (intervention_id,),
            ).fetchone()
        return self._from_row(row) if row is not None else None

    def get_all(self) -> list[Intervention]:
        """Retourne toutes les interventions, la plus récente d'abord."""
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM interventions ORDER BY created_at DESC, id ASC"
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def update(self, intervention: Intervention) -> Intervention:
        """Met à jour une intervention existante. Lève KeyError si elle n'existe pas.

        L'objet est revalidé avant écriture ; son ``updated_at`` n'est modifié
        qu'après succès de la mise à jour.
        """
        intervention.validate()
        updated_at = utc_now()
        sql = (
            "UPDATE interventions SET "
            "title = ?, target_ip = ?, operator = ?, agent = ?, llm = ?, "
            "status = ?, started_at = ?, ended_at = ?, updated_at = ? "
            "WHERE id = ?"
        )
        params = (
            intervention.title,
            intervention.target_ip,
            intervention.operator,
            intervention.agent,
            intervention.llm,
            intervention.status,
            intervention.started_at,
            intervention.ended_at,
            updated_at,
            intervention.id,
        )
        with self._db.transaction() as conn:
            cursor = conn.execute(sql, params)
            if cursor.rowcount == 0:
                raise KeyError(f"Intervention introuvable : {intervention.id}")
        intervention.updated_at = updated_at
        return intervention

    def delete(self, intervention_id: str) -> bool:
        """Supprime une intervention SANS données liées. Retourne True si supprimée.

        Les traces d'audit ne sont jamais supprimées en cascade : si des données
        référencent l'intervention, ``InterventionHasDependentsError`` est levée
        et rien n'est supprimé.
        """
        try:
            with self._db.transaction() as conn:
                cursor = conn.execute(
                    "DELETE FROM interventions WHERE id = ?",
                    (intervention_id,),
                )
                return cursor.rowcount > 0
        except sqlite3.IntegrityError as exc:
            raise InterventionHasDependentsError(
                intervention_id, self.count_dependents(intervention_id)
            ) from exc

    def count_dependents(self, intervention_id: str) -> dict[str, int]:
        """Nombre de lignes liées à l'intervention, par table."""
        counts: dict[str, int] = {}
        with self._db.connection() as conn:
            for table in DEPENDENT_TABLES:  # noms fixes (constante), jamais saisis
                counts[table] = conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE intervention_id = ?",
                    (intervention_id,),
                ).fetchone()[0]
        return counts

    def exists(self, intervention_id: str) -> bool:
        """Indique si une intervention existe."""
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM interventions WHERE id = ? LIMIT 1",
                (intervention_id,),
            ).fetchone()
        return row is not None

    # -- conversions objet <-> ligne -------------------------------------------

    @staticmethod
    def _to_params(i: Intervention) -> tuple:
        return (
            i.id, i.title, i.target_ip, i.operator, i.agent, i.llm,
            i.status, i.started_at, i.ended_at, i.created_at, i.updated_at,
        )

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Intervention:
        return Intervention(
            id=row["id"],
            title=row["title"],
            target_ip=row["target_ip"],
            operator=row["operator"],
            agent=row["agent"],
            llm=row["llm"],
            status=row["status"],
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
