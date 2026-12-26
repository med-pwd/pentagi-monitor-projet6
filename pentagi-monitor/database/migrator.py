"""Moteur de migration du schéma SQLite (versionnage, atomicité, cohérence).

Principes
---------
* Les migrations sont des fichiers SQL numérotés et contigus :
  ``database/migrations/NNNN_nom.sql`` (1..N). Un fichier compagnon facultatif
  ``NNNN_nom.precheck.sql`` contient des requêtes de lecture qui doivent ne
  renvoyer AUCUNE ligne ; sinon la migration est refusée sans rien modifier.
* Une migration appliquée est immuable : son SHA-256 est enregistré et toute
  modification ultérieure du fichier bloque le démarrage.
* Deux sources de version concordantes : ``PRAGMA user_version`` (en-tête du
  fichier) et la table ``schema_migrations`` (journal détaillé).
* Chaque migration s'exécute dans UNE transaction ``BEGIN IMMEDIATE`` :
  instructions, ``PRAGMA foreign_key_check``, journal et ``user_version`` sont
  validés ou annulés ensemble. ``executescript`` n'est jamais utilisé, car il
  valide (COMMIT) implicitement la transaction en cours.
* Une base NEUVE est créée en une seule transaction (toutes les migrations) :
  aucun état intermédiaire n'est visible d'un processus concurrent.
* Une base existante n'est JAMAIS migrée sans ``allow_upgrade=True`` ; elle est
  sauvegardée et la sauvegarde vérifiée avant toute écriture.
* Aucune donnée n'est jamais supprimée ni corrigée automatiquement.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from database.errors import (
    BackupError,
    LegacySchemaMismatchError,
    MigrationChecksumError,
    MigrationExecutionError,
    MigrationFileError,
    MigrationPrecheckError,
    MigrationRequiredError,
    SchemaConsistencyError,
    SchemaDriftError,
    SchemaVersionError,
    UnknownSchemaStateError,
)
from models.common import utc_now

if TYPE_CHECKING:  # pragma: no cover
    from database.connection import Database

MIGRATION_FILE_RE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
PRECHECK_FILE_RE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.precheck\.sql$")
FOREIGN_KEYS_OFF_RE = re.compile(r"^--\s*@foreign_keys:\s*off\s*$", re.MULTILINE | re.IGNORECASE)
MIN_SQLITE_VERSION = (3, 35, 0)
JOURNAL_TABLE = "schema_migrations"

JOURNAL_DDL = """
CREATE TABLE schema_migrations (
    version       INTEGER PRIMARY KEY CHECK (version > 0),
    name          TEXT    NOT NULL CHECK (length(name) > 0),
    checksum      TEXT    NOT NULL CHECK (length(checksum) = 64),
    schema_hash   TEXT    NOT NULL CHECK (length(schema_hash) = 64),
    applied_at    TEXT    NOT NULL,
    execution_ms  INTEGER NOT NULL CHECK (execution_ms >= 0),
    baseline      INTEGER NOT NULL DEFAULT 0 CHECK (baseline IN (0, 1))
)
"""

# Correspondance table -> modèle, pour le contrôle de parité colonnes/champs.
TABLE_MODELS = {
    "interventions": "Intervention",
    "events": "Event",
    "approvals": "Approval",
    "evidences": "Evidence",
    "findings": "Finding",
    "evaluations": "Evaluation",
    "report_corrections": "ReportCorrection",
    "import_batches": "ImportBatch",
    "custody_events": "CustodyEvent",
    "evidence_event_links": "EvidenceEventLink",
    "evidence_finding_links": "EvidenceFindingLink",
}


# -- Fichiers de migration --------------------------------------------------------


@dataclass(frozen=True)
class Migration:
    """Une migration chargée depuis le disque."""

    version: int
    name: str
    path: Path
    sql: str
    checksum: str
    foreign_keys_off: bool
    precheck_sql: str | None = None

    @property
    def label(self) -> str:
        return f"{self.version:04d}_{self.name}"


def file_checksum(path: Path) -> str:
    """SHA-256 du fichier, fins de ligne normalisées en LF.

    La normalisation évite un faux refus quand Git convertit LF <-> CRLF sous
    Windows ; tout autre changement d'octet modifie l'empreinte.
    """
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def _has_code(sql: str) -> bool:
    """Vrai si le texte contient autre chose que des blancs et des commentaires `--`."""
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("--"):
            return True
    return False


def split_statements(sql: str) -> list[str]:
    """Découpe un script SQL en instructions complètes (gère BEGIN...END des triggers)."""
    statements: list[str] = []
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            if _has_code(buffer):
                statements.append(buffer.strip())
            buffer = ""
    if _has_code(buffer):
        raise MigrationFileError(f"Instruction SQL incomplète en fin de script : {buffer.strip()[:120]!r}")
    return statements


def load_migrations(migrations_dir: Path) -> list[Migration]:
    """Charge et valide les migrations : nommage, unicité, contiguïté 1..N."""
    if not migrations_dir.is_dir():
        raise MigrationFileError(f"Dossier de migrations introuvable : {migrations_dir}")

    mains: dict[int, Path] = {}
    prechecks: dict[int, Path] = {}
    for path in sorted(migrations_dir.iterdir()):
        if path.is_dir() or path.name.startswith(".") or path.suffix == ".py":
            continue
        if path.name == "__pycache__":
            continue
        pre = PRECHECK_FILE_RE.match(path.name)
        main = MIGRATION_FILE_RE.match(path.name)
        if pre:
            version = int(pre.group(1))
            if version in prechecks:
                raise MigrationFileError(f"Deux précontrôles pour la version {version} : {path.name}")
            prechecks[version] = path
        elif main:
            version = int(main.group(1))
            if version in mains:
                raise MigrationFileError(
                    f"Version {version} en double : {mains[version].name} et {path.name}"
                )
            mains[version] = path
        else:
            raise MigrationFileError(
                f"Fichier inattendu dans {migrations_dir.name}/ : {path.name} "
                "(attendu NNNN_nom.sql ou NNNN_nom.precheck.sql)"
            )

    if not mains:
        raise MigrationFileError(f"Aucune migration dans {migrations_dir}")
    expected = list(range(1, len(mains) + 1))
    if sorted(mains) != expected:
        raise MigrationFileError(
            f"Versions non contiguës : {sorted(mains)} (attendu {expected})"
        )

    migrations: list[Migration] = []
    for version in expected:
        path = mains[version]
        name = MIGRATION_FILE_RE.match(path.name).group(2)  # type: ignore[union-attr]
        precheck_sql = None
        if version in prechecks:
            pre_name = PRECHECK_FILE_RE.match(prechecks[version].name).group(2)  # type: ignore[union-attr]
            if pre_name != name:
                raise MigrationFileError(
                    f"Précontrôle {prechecks[version].name} sans migration correspondante"
                )
            precheck_sql = prechecks[version].read_text(encoding="utf-8")
        sql = path.read_text(encoding="utf-8")
        split_statements(sql)  # échoue tôt si le script est mal formé
        migrations.append(
            Migration(
                version=version,
                name=name,
                path=path,
                sql=sql,
                checksum=file_checksum(path),
                foreign_keys_off=bool(FOREIGN_KEYS_OFF_RE.search(sql)),
                precheck_sql=precheck_sql,
            )
        )
    orphans = set(prechecks) - set(mains)
    if orphans:
        raise MigrationFileError(f"Précontrôle(s) sans migration : versions {sorted(orphans)}")
    return migrations


# -- Inspection du schéma ---------------------------------------------------------


def _quote_ident(name: str) -> str:
    """Identifiant SQL entre guillemets (noms issus de sqlite_master, jamais d'un utilisateur)."""
    return '"' + name.replace('"', '""') + '"'


def _normalize_sql(sql: str | None) -> str:
    if sql is None:
        return ""
    return re.sub(r"\s+", " ", sql).strip().lower().replace('"', "")


def schema_fingerprint(conn: sqlite3.Connection) -> str:
    """Empreinte SHA-256 de la structure (tables, colonnes, FK, index, triggers, CHECK).

    Exclut ``schema_migrations`` et les objets internes ``sqlite_*`` (hors
    index automatiques, décrits via ``index_list``).
    """
    objects = conn.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' AND tbl_name <> ? ORDER BY type, name",
        (JOURNAL_TABLE,),
    ).fetchall()
    description: list[dict] = []
    for obj_type, name, tbl_name, sql in objects:
        entry: dict = {"type": obj_type, "name": name, "tbl": tbl_name, "sql": _normalize_sql(sql)}
        if obj_type == "table":
            ident = _quote_ident(name)
            entry["columns"] = [list(r) for r in conn.execute(f"PRAGMA table_xinfo({ident})")]
            entry["foreign_keys"] = [list(r) for r in conn.execute(f"PRAGMA foreign_key_list({ident})")]
            indexes = []
            for idx in conn.execute(f"PRAGMA index_list({ident})").fetchall():
                idx_name = idx[1]
                cols = [list(r) for r in conn.execute(f"PRAGMA index_info({_quote_ident(idx_name)})")]
                indexes.append([idx_name, idx[2], idx[3], idx[4], cols])
            entry["indexes"] = sorted(indexes, key=lambda x: x[0])
        description.append(entry)
    payload = json.dumps(description, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _user_object_count(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
    ).fetchone()[0]


def _journal_exists(conn: sqlite3.Connection) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (JOURNAL_TABLE,)
    ).fetchone() is not None


def _user_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


@dataclass(frozen=True)
class JournalEntry:
    version: int
    name: str
    checksum: str
    schema_hash: str
    applied_at: str
    execution_ms: int
    baseline: bool


def _read_journal(conn: sqlite3.Connection) -> list[JournalEntry]:
    if not _journal_exists(conn):
        return []
    rows = conn.execute(
        "SELECT version, name, checksum, schema_hash, applied_at, execution_ms, baseline "
        "FROM schema_migrations ORDER BY version"
    ).fetchall()
    return [
        JournalEntry(int(r[0]), r[1], r[2], r[3], r[4], int(r[5]), bool(r[6])) for r in rows
    ]


def check_model_parity(conn: sqlite3.Connection) -> list[str]:
    """Compare les colonnes de chaque table aux champs de son modèle @dataclass."""
    import dataclasses

    import models

    problems: list[str] = []
    for table, model_name in TABLE_MODELS.items():
        model = getattr(models, model_name)
        fields = {f.name for f in dataclasses.fields(model)}
        columns = {r[1] for r in conn.execute(f"PRAGMA table_info({_quote_ident(table)})")}
        if not columns:
            problems.append(f"table absente : {table}")
        elif columns != fields:
            problems.append(
                f"{table} <-> {model_name} : colonnes seules {sorted(columns - fields)}, "
                f"champs seuls {sorted(fields - columns)}"
            )
    return problems


def _run_precheck(conn: sqlite3.Connection, migration: Migration) -> list[tuple]:
    violations: list[tuple] = []
    if not migration.precheck_sql:
        return violations
    for statement in split_statements(migration.precheck_sql):
        violations.extend(tuple(r) for r in conn.execute(statement).fetchall())
    return violations


# -- Rapports -----------------------------------------------------------------------


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    sha256: str
    integrity: str
    row_counts: dict[str, int]


@dataclass
class MigrationStatus:
    state: str  # fresh | legacy | managed
    current_version: int
    latest_version: int
    pending: list[Migration] = field(default_factory=list)
    journal: list[JournalEntry] = field(default_factory=list)

    @property
    def up_to_date(self) -> bool:
        return self.state == "managed" and not self.pending


@dataclass
class MigrationReport:
    state_before: str
    from_version: int
    to_version: int
    baseline_adopted: bool = False
    applied: list[str] = field(default_factory=list)
    backup: BackupInfo | None = None


# -- Moteur -------------------------------------------------------------------------


class MigrationRunner:
    """Applique les migrations en attente de façon atomique et vérifiable."""

    def __init__(self, database: "Database") -> None:
        self._db = database
        settings = database.settings
        self._db_path: Path = settings.db_path
        self._migrations_dir: Path = settings.migrations_dir
        self._backup_dir: Path = settings.backup_dir or settings.db_path.parent / "backups"
        self._migrations: list[Migration] | None = None
        self._expected_v1: str | None = None

    # -- chargement ---------------------------------------------------------------

    @property
    def migrations(self) -> list[Migration]:
        if self._migrations is None:
            self._migrations = load_migrations(self._migrations_dir)
        return self._migrations

    @property
    def latest_version(self) -> int:
        return self.migrations[-1].version

    def _expected_v1_fingerprint(self) -> str:
        """Empreinte du schéma obtenu en appliquant 0001 sur une base vierge en mémoire."""
        if self._expected_v1 is None:
            mem = sqlite3.connect(":memory:", isolation_level=None)
            try:
                for statement in split_statements(self.migrations[0].sql):
                    mem.execute(statement)
                self._expected_v1 = schema_fingerprint(mem)
            finally:
                mem.close()
        return self._expected_v1

    @staticmethod
    def _check_sqlite_version() -> None:
        if sqlite3.sqlite_version_info < MIN_SQLITE_VERSION:
            raise UnknownSchemaStateError(
                f"SQLite {sqlite3.sqlite_version} trop ancien "
                f"(minimum {'.'.join(map(str, MIN_SQLITE_VERSION))})"
            )

    def _inspect_connection(self) -> sqlite3.Connection:
        """Connexion d'inspection : aucun PRAGMA d'écriture, aucune modification."""
        conn = sqlite3.connect(str(self._db_path), timeout=30.0, isolation_level=None)
        return conn

    # -- diagnostic ---------------------------------------------------------------

    def status(self) -> MigrationStatus:
        """Diagnostic en lecture seule. Lève une erreur sur tout état non sûr."""
        self._check_sqlite_version()
        migrations = self.migrations
        latest = self.latest_version
        by_version = {m.version: m for m in migrations}

        conn = self._inspect_connection()
        try:
            user_version = _user_version(conn)
            journal = _read_journal(conn)
            has_journal = _journal_exists(conn)
            objects = _user_object_count(conn)

            if has_journal:
                state = "managed"
                versions = [e.version for e in journal]
                current = versions[-1] if versions else 0
                if versions != list(range(1, len(versions) + 1)):
                    raise SchemaConsistencyError(f"Journal non contigu : versions {versions}")
                if current > latest or user_version > latest:
                    raise SchemaVersionError(
                        f"La base est en version {max(current, user_version)}, le code ne "
                        f"connaît que {latest} : mettez l'application à jour."
                    )
                if user_version != current:
                    raise SchemaConsistencyError(
                        f"user_version={user_version} différent du journal ({current})."
                    )
                for entry in journal:
                    migration = by_version[entry.version]
                    if entry.checksum != migration.checksum or entry.name != migration.name:
                        raise MigrationChecksumError(
                            f"La migration {migration.label} a été modifiée après application "
                            f"(enregistré {entry.checksum[:12]}…, fichier {migration.checksum[:12]}…). "
                            "Ne modifiez jamais une migration appliquée : créez-en une nouvelle."
                        )
            elif objects == 0:
                if user_version != 0:
                    raise UnknownSchemaStateError(
                        f"Base sans table mais user_version={user_version}."
                    )
                state, current = "fresh", 0
            elif user_version == 0:
                state, current = "legacy", 0
                if schema_fingerprint(conn) != self._expected_v1_fingerprint():
                    raise LegacySchemaMismatchError(
                        "Base non versionnée dont le schéma diffère de 0001_initial : "
                        "aucune adoption automatique. Analyse manuelle requise."
                    )
            else:
                if user_version > latest:
                    raise SchemaVersionError(
                        f"La base est en version {user_version}, le code ne connaît que {latest}."
                    )
                raise UnknownSchemaStateError(
                    f"Tables présentes, user_version={user_version} mais pas de journal "
                    f"{JOURNAL_TABLE} : état non reconnu."
                )
        finally:
            conn.close()

        if state == "legacy":
            pending = migrations[1:]  # 0001 sera adoptée (baseline), pas exécutée
        else:
            pending = [m for m in migrations if m.version > current]
        return MigrationStatus(state, current, latest, pending, journal)

    # -- migration ----------------------------------------------------------------

    def migrate(self, *, allow_upgrade: bool = False) -> MigrationReport:
        """Amène la base à la dernière version.

        Une base neuve est créée automatiquement. Une base EXISTANTE n'est migrée
        que si ``allow_upgrade=True`` ; sinon ``MigrationRequiredError``.
        """
        status = self.status()
        report = MigrationReport(status.state, status.current_version, status.current_version)

        if status.state == "managed" and not status.pending:
            self.verify_schema()
            return report

        if status.state != "fresh" and not allow_upgrade:
            target = self.latest_version
            raise MigrationRequiredError(
                f"La base {self._db_path} ({status.state}, version {status.current_version}) "
                f"doit être migrée vers la version {target}. Montée de version non "
                "autorisée automatiquement : lancez « python -m database.migrate apply "
                "--confirm » après validation (une sauvegarde sera faite)."
            )

        if status.state == "fresh":
            conn = self._db.open_connection()
            try:
                created = self._create_fresh(conn, status.pending)
            finally:
                conn.close()
            if not created:
                # Un autre processus a créé la base entre le diagnostic et le verrou.
                return self.migrate(allow_upgrade=allow_upgrade)
            report.applied = [m.label for m in status.pending]
            report.to_version = self.latest_version
            self.verify_schema()
            return report

        self._preflight(status)
        report.backup = self._backup(status.current_version, self.latest_version)

        conn = self._db.open_connection()
        try:
            if status.state == "legacy":
                report.baseline_adopted = self._adopt_baseline(conn)
            for migration in status.pending:
                if self._apply(conn, migration):
                    report.applied.append(migration.label)
        finally:
            conn.close()

        report.to_version = self.latest_version
        self.verify_schema()
        return report

    def _preflight(self, status: MigrationStatus) -> None:
        """Contrôles en LECTURE SEULE avant toute écriture (et avant la sauvegarde)."""
        first = status.pending[0] if status.pending else None
        conn = self._inspect_connection()
        try:
            orphans = conn.execute("PRAGMA foreign_key_check").fetchall()
            if orphans:
                version = first.version if first else 0
                name = first.name if first else "preflight"
                raise MigrationPrecheckError(
                    version, name,
                    [(r[0], str(r[1]), f"référence orpheline vers {r[2]}") for r in orphans],
                )
            if first is not None:
                violations = _run_precheck(conn, first)
                if violations:
                    raise MigrationPrecheckError(first.version, first.name, violations)
        finally:
            conn.close()

    def _adopt_baseline(self, conn: sqlite3.Connection) -> bool:
        """Base historique conforme à 0001 : crée le journal et enregistre 0001 (baseline)."""
        first = self.migrations[0]
        conn.execute("BEGIN IMMEDIATE")
        try:
            if _journal_exists(conn):  # adoptée entre-temps par un autre processus
                conn.execute("ROLLBACK")
                return False
            if _user_version(conn) != 0:
                raise UnknownSchemaStateError("user_version modifié pendant l'adoption.")
            fingerprint = schema_fingerprint(conn)
            if fingerprint != self._expected_v1_fingerprint():
                raise LegacySchemaMismatchError("Le schéma a changé pendant l'adoption.")
            conn.execute(JOURNAL_DDL)
            conn.execute(
                "INSERT INTO schema_migrations "
                "(version, name, checksum, schema_hash, applied_at, execution_ms, baseline) "
                "VALUES (?, ?, ?, ?, ?, 0, 1)",
                (first.version, first.name, first.checksum, fingerprint, utc_now()),
            )
            conn.execute(f"PRAGMA user_version = {int(first.version)}")
            conn.execute("COMMIT")
            return True
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

    @staticmethod
    def _run_body(conn: sqlite3.Connection, migration: Migration) -> None:
        """Corps d'une migration, DANS une transaction ouverte par l'appelant :
        précontrôle, instructions, foreign_key_check, journal, user_version."""
        violations = _run_precheck(conn, migration)
        if violations:
            raise MigrationPrecheckError(migration.version, migration.name, violations)

        started = time.perf_counter()
        for index, statement in enumerate(split_statements(migration.sql)):
            try:
                conn.execute(statement)
            except sqlite3.Error as exc:
                raise MigrationExecutionError(
                    migration.version, migration.name, index, statement, exc
                ) from exc

        orphans = conn.execute("PRAGMA foreign_key_check").fetchall()
        if orphans:
            raise MigrationExecutionError(
                migration.version, migration.name, None, None,
                sqlite3.IntegrityError(
                    f"PRAGMA foreign_key_check : {len(orphans)} violation(s), "
                    f"ex. {[tuple(r) for r in orphans[:5]]}"
                ),
            )

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        conn.execute(
            "INSERT INTO schema_migrations "
            "(version, name, checksum, schema_hash, applied_at, execution_ms, baseline) "
            "VALUES (?, ?, ?, ?, ?, ?, 0)",
            (migration.version, migration.name, migration.checksum,
             schema_fingerprint(conn), utc_now(), elapsed_ms),
        )
        conn.execute(f"PRAGMA user_version = {int(migration.version)}")

    def _create_fresh(self, conn: sqlite3.Connection, migrations: list[Migration]) -> bool:
        """Base neuve : TOUTES les migrations dans UNE transaction.

        Aucun état intermédiaire (v1 sans v2…) n'est jamais visible d'un autre
        processus. Retourne False si la base a été créée entre-temps ailleurs.
        """
        conn.execute("PRAGMA foreign_keys = OFF")  # doit précéder BEGIN
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if _journal_exists(conn):
                    conn.execute("ROLLBACK")
                    return False
                if _user_object_count(conn) != 0 or _user_version(conn) != 0:
                    raise UnknownSchemaStateError(
                        "La base n'est plus vide : création initiale abandonnée."
                    )
                conn.execute(JOURNAL_DDL)
                for migration in migrations:
                    self._run_body(conn, migration)
                conn.execute("COMMIT")
                return True
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON")

    def _apply(self, conn: sqlite3.Connection, migration: Migration) -> bool:
        """Applique UNE migration dans UNE transaction. Retourne False si déjà appliquée."""
        if migration.foreign_keys_off:
            # Sans effet à l'intérieur d'une transaction : doit précéder BEGIN.
            conn.execute("PRAGMA foreign_keys = OFF")
        try:
            conn.execute("BEGIN IMMEDIATE")  # verrou d'écriture : sérialise les processus
            try:
                # Relecture SOUS VERROU : un autre processus a pu migrer entre-temps.
                if not _journal_exists(conn):
                    raise UnknownSchemaStateError(
                        "Journal absent sur une base existante : adoption requise."
                    )
                applied = [e.version for e in _read_journal(conn)]
                if migration.version in applied:
                    conn.execute("ROLLBACK")
                    return False
                current = applied[-1] if applied else 0
                if current != migration.version - 1:
                    raise SchemaConsistencyError(
                        f"Impossible d'appliquer {migration.label} : base en version {current}."
                    )
                self._run_body(conn, migration)
                conn.execute("COMMIT")
                return True
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        finally:
            if migration.foreign_keys_off:
                conn.execute("PRAGMA foreign_keys = ON")

    # -- sauvegarde ----------------------------------------------------------------

    def _backup(self, from_version: int, to_version: int) -> BackupInfo:
        """Sauvegarde à chaud (API backup) puis vérification d'intégrité de la copie."""
        try:
            self._backup_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise BackupError(
                f"Dossier de sauvegarde inutilisable ({self._backup_dir}) : {exc}. "
                "Migration annulée, aucune modification."
            ) from exc
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        base = f"{self._db_path.stem}_v{from_version}_to_v{to_version}_{stamp}"
        destination = self._backup_dir / f"{base}.db"
        counter = 1
        while destination.exists():  # ne jamais écraser une sauvegarde
            destination = self._backup_dir / f"{base}_{counter}.db"
            counter += 1

        source = self._inspect_connection()
        target = sqlite3.connect(str(destination))
        try:
            source.backup(target)
        except sqlite3.Error as exc:
            raise BackupError(f"Échec de la sauvegarde vers {destination} : {exc}") from exc
        finally:
            target.close()

        try:
            tables = [r[0] for r in source.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )]
            source_counts = {
                t: source.execute(f"SELECT COUNT(*) FROM {_quote_ident(t)}").fetchone()[0]
                for t in tables
            }
            source_version = _user_version(source)
        finally:
            source.close()

        check = sqlite3.connect(f"file:{destination.as_posix()}?mode=ro", uri=True)
        try:
            integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
            backup_counts = {
                t: check.execute(f"SELECT COUNT(*) FROM {_quote_ident(t)}").fetchone()[0]
                for t in tables
            }
            backup_version = _user_version(check)
        except sqlite3.Error as exc:
            raise BackupError(f"Sauvegarde illisible ({destination}) : {exc}") from exc
        finally:
            check.close()

        if integrity != "ok":
            raise BackupError(f"Sauvegarde non intègre ({destination}) : {integrity}")
        if backup_counts != source_counts or backup_version != source_version:
            raise BackupError(
                f"Sauvegarde incomplète ({destination}) : {backup_counts} != {source_counts}"
            )
        digest = hashlib.sha256(destination.read_bytes()).hexdigest()
        return BackupInfo(destination, digest, integrity, backup_counts)

    # -- cohérence -----------------------------------------------------------------

    def verify_schema(self) -> None:
        """Vérifie version, journal, checksums, empreinte, FK et parité modèles."""
        by_version = {m.version: m for m in self.migrations}
        latest = self.latest_version
        conn = self._inspect_connection()
        try:
            if not _journal_exists(conn):
                raise SchemaConsistencyError(f"Table {JOURNAL_TABLE} absente.")
            journal = _read_journal(conn)
            versions = [e.version for e in journal]
            if versions != list(range(1, len(versions) + 1)):
                raise SchemaConsistencyError(f"Journal non contigu : {versions}")
            current = versions[-1] if versions else 0
            if current > latest:
                raise SchemaVersionError(f"Base en version {current}, code en version {latest}.")
            if current < latest:
                raise SchemaConsistencyError(
                    f"Migrations en attente : base en version {current}, code en version {latest}."
                )
            user_version = _user_version(conn)
            if user_version != current:
                raise SchemaConsistencyError(
                    f"user_version={user_version} différent du journal ({current})."
                )
            for entry in journal:
                migration = by_version[entry.version]
                if entry.checksum != migration.checksum or entry.name != migration.name:
                    raise MigrationChecksumError(
                        f"La migration {migration.label} a été modifiée après application."
                    )
            if schema_fingerprint(conn) != journal[-1].schema_hash:
                raise SchemaDriftError(
                    "Le schéma réel ne correspond plus à l'empreinte enregistrée par la "
                    f"migration {journal[-1].version} (modification manuelle ?)."
                )
            orphans = conn.execute("PRAGMA foreign_key_check").fetchall()
            if orphans:
                raise SchemaConsistencyError(
                    f"PRAGMA foreign_key_check : {len(orphans)} violation(s)."
                )
            problems = check_model_parity(conn)
            if problems:
                raise SchemaConsistencyError("Parité modèles/tables rompue : " + "; ".join(problems))
        finally:
            conn.close()
