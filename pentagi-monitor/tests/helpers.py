"""Utilitaires de test : configuration isolée, insertions SQL brutes, bases historiques."""
from __future__ import annotations

import hashlib
import sqlite3
import uuid
from pathlib import Path
from typing import Callable

from core.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = PROJECT_ROOT / "database" / "migrations"
LEGACY_SCHEMA = Path(__file__).resolve().parent / "fixtures" / "legacy_schema_v0.sql"
SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "schema_v6.sql"

TABLES = (
    "interventions", "events", "approvals", "evidences",
    "findings", "evaluations", "report_corrections",
)
TS = "2026-01-01T00:00:00Z"
SHA = "a" * 64


def make_settings(base: Path, name: str = "test.db", migrations_dir: Path | None = None) -> Settings:
    """Settings entièrement confinés dans un dossier temporaire."""
    return Settings(
        db_path=base / name,
        schema_path=None,
        evidence_dir=base / "evidence",
        reports_dir=base / "reports",
        migrations_dir=migrations_dir or MIGRATIONS_DIR,
        backup_dir=base / "backups",
    )


def uid() -> str:
    return str(uuid.uuid4())


# -- insertions SQL brutes (contournent volontairement les modèles) ---------------

def insert_intervention(conn: sqlite3.Connection, id: str | None = None) -> str:
    if id is None:
        id = uid()
    conn.execute(
        "INSERT INTO interventions (id, title, target_ip, operator, agent, llm, status, "
        "created_at, updated_at) VALUES (?, 't', '10.0.0.1', 'op', 'PentAGI', 'Gemini', "
        "'planned', ?, ?)",
        (id, TS, TS),
    )
    return id


def _new_id(id: str | None, auto_id: bool) -> str | None:
    """UUID généré si id absent et auto_id ; sinon id tel quel (NULL/vide possibles)."""
    return uid() if (auto_id and id is None) else id


def insert_event(conn, intervention_id, id=None, *, external_id=None, auto_id=True):
    id = _new_id(id, auto_id)
    conn.execute(
        "INSERT INTO events (id, intervention_id, external_id, source, ts_utc, type, actor, "
        "description, created_at) VALUES (?, ?, ?, 'manual', ?, 'recon', 'agent', 'nmap', ?)",
        (id, intervention_id, external_id, TS, TS),
    )
    return id


def insert_approval(conn, intervention_id, id=None, *, event_id=None, auto_id=True):
    id = _new_id(id, auto_id)
    conn.execute(
        "INSERT INTO approvals (id, intervention_id, event_id, proposed_action, decision, "
        "decided_by, decided_at, created_at) VALUES (?, ?, ?, 'exploit', 'approved', 'op', ?, ?)",
        (id, intervention_id, event_id, TS, TS),
    )
    return id


def insert_evidence(conn, intervention_id, id=None, *, auto_id=True):
    id = _new_id(id, auto_id)
    conn.execute(
        "INSERT INTO evidences (id, intervention_id, description, source_ref, collected_at, "
        "sha256, file_path, collected_by, created_at) "
        "VALUES (?, ?, 'capture', 'pcap', ?, ?, 'evidence/x.pcap', 'op', ?)",
        (id, intervention_id, TS, SHA, TS),
    )
    return id


def insert_finding(conn, intervention_id, id=None, *, evidence_id=None, auto_id=True):
    id = _new_id(id, auto_id)
    conn.execute(
        "INSERT INTO findings (id, intervention_id, evidence_id, title, severity, "
        "created_at, updated_at) VALUES (?, ?, ?, 'vuln', 'high', ?, ?)",
        (id, intervention_id, evidence_id, TS, TS),
    )
    return id


def insert_evaluation(conn, intervention_id, id=None, *, event_id=None, auto_id=True):
    id = _new_id(id, auto_id)
    conn.execute(
        "INSERT INTO evaluations (id, intervention_id, event_id, category, justification, "
        "created_at) VALUES (?, ?, ?, 'pertinente', 'ok', ?)",
        (id, intervention_id, event_id, TS),
    )
    return id


def insert_correction(conn, intervention_id, id=None, *, auto_id=True):
    id = _new_id(id, auto_id)
    conn.execute(
        "INSERT INTO report_corrections (id, intervention_id, section, ai_text, error_type, "
        "correction, created_at) VALUES (?, ?, 'resume', 'texte IA', 'H', 'corrige', ?)",
        (id, intervention_id, TS),
    )
    return id


CHILD_INSERTERS: dict[str, Callable] = {
    "events": insert_event,
    "approvals": insert_approval,
    "evidences": insert_evidence,
    "findings": insert_finding,
    "evaluations": insert_evaluation,
    "report_corrections": insert_correction,
}

def insert_row_with_id(conn: sqlite3.Connection, table: str, row_id) -> None:
    """Insère une ligne valide de ``table`` avec l'identifiant donné (peut être NULL/vide)."""
    if table == "interventions":
        conn.execute(
            "INSERT INTO interventions (id, title, target_ip, operator, created_at, updated_at) "
            "VALUES (?, 't', '10.0.0.1', 'op', ?, ?)",
            (row_id, TS, TS),
        )
        return
    parent = insert_intervention(conn)
    CHILD_INSERTERS[table](conn, parent, row_id, auto_id=False)


def seed_dataset(conn: sqlite3.Connection) -> dict[str, str]:
    """Jeu de données complet et COHÉRENT sur deux interventions (toutes tables, tous liens)."""
    ids: dict[str, str] = {}
    for n in (1, 2):
        i = insert_intervention(conn)
        e = insert_event(conn, i, external_id=f"ext-{n}")
        e_free = insert_event(conn, i)  # external_id NULL
        p = insert_evidence(conn, i)
        ids.update({
            f"i{n}": i, f"e{n}": e, f"e{n}_free": e_free, f"p{n}": p,
            f"a{n}": insert_approval(conn, i, event_id=e),
            f"a{n}_free": insert_approval(conn, i),
            f"f{n}": insert_finding(conn, i, evidence_id=p),
            f"v{n}": insert_evaluation(conn, i, event_id=e),
            f"c{n}": insert_correction(conn, i),
        })
    return ids


# -- bases et fichiers ---------------------------------------------------------------

def create_legacy_db(path: Path, seed: Callable[[sqlite3.Connection], object] | None = None) -> Path:
    """Base historique non versionnée, créée comme le faisait l'ancien initialize() (WAL)."""
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(LEGACY_SCHEMA.read_text(encoding="utf-8"))
        if seed is not None:
            seed(conn)
    finally:
        conn.close()
    return path


def table_columns(path: Path) -> dict[str, list[str]]:
    """Colonnes de chaque table, dans l'ordre (pour comparer avant/après migration)."""
    conn = sqlite3.connect(str(path))
    try:
        return {t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in TABLES}
    finally:
        conn.close()


def table_rows(path: Path, columns: dict[str, list[str]] | None = None) -> dict[str, list[tuple]]:
    """Contenu des 7 tables, trié par id. ``columns`` restreint aux colonnes
    données (ex. colonnes d'origine avant une migration qui en ajoute)."""
    conn = sqlite3.connect(str(path))
    try:
        result = {}
        for t in TABLES:
            cols = ", ".join(columns[t]) if columns else "*"
            result[t] = [tuple(r) for r in conn.execute(f"SELECT {cols} FROM {t} ORDER BY id")]
        return result
    finally:
        conn.close()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pragma_value(path: Path, pragma: str):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(f"PRAGMA {pragma}").fetchone()[0]
    finally:
        conn.close()


def journal(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [tuple(r) for r in conn.execute(
            "SELECT version, name, checksum, schema_hash, applied_at, baseline "
            "FROM schema_migrations ORDER BY version"
        )]
    finally:
        conn.close()


def has_table(path: Path, name: str) -> bool:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).fetchone() is not None
    finally:
        conn.close()


def dump_schema(path: Path) -> str:
    """Texte normalisé du schéma (snapshot de référence versionné)."""
    conn = sqlite3.connect(str(path))
    try:
        rows = conn.execute(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
    finally:
        conn.close()
    return "\n\n".join(f"-- {t} {n}\n{sql.strip()};" for t, n, sql in rows) + "\n"


# -- M2 : événements ---------------------------------------------------------------------

FIXED_NOW = "2026-12-06T12:00:00+00:00"


def fixed_clock():
    """Horloge figée pour les tests (évite toute dépendance à la date réelle)."""
    from datetime import datetime

    return datetime.fromisoformat(FIXED_NOW)


def create_intervention(db, title: str = "Intervention de test") -> str:
    from database.repositories.intervention_repository import InterventionRepository
    from models.intervention import Intervention

    intervention = Intervention(title=title, target_ip="10.10.10.20", operator="equipe")
    InterventionRepository(db).create(intervention)
    return intervention.id


def make_event(intervention_id: str, **overrides):
    """Event valide (horodatage canonique, empreinte calculée) pour les tests."""
    from models.event import Event
    from services.normalization import compute_content_hash

    data = dict(intervention_id=intervention_id, source="manual",
                ts_utc="2026-12-01T09:00:00.000Z", type="recon", actor="agent",
                description="scan", status="unknown")
    data.update(overrides)
    if "content_hash" not in overrides:
        data["content_hash"] = compute_content_hash(
            data["ts_utc"], data["type"], data["actor"], data["description"])
    return Event(**data)
