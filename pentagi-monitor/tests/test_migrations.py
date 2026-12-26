"""Moteur de migration (audit M3) : versionnage, atomicité, sauvegarde, cohérence.

Toutes les bases sont temporaires (tmp_path). Les bases « historiques » sont
recréées à partir de tests/fixtures/legacy_schema_v0.sql, copie figée du
schéma d'avant les migrations, AVEC des données : on ne suppose jamais que la
base à migrer est vide.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
from pathlib import Path

import pytest

from database.connection import Database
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
)
from database.migrator import (
    MigrationRunner,
    check_model_parity,
    file_checksum,
    load_migrations,
    schema_fingerprint,
    split_statements,
)
from tests.helpers import (
    MIGRATIONS_DIR,
    SNAPSHOT,
    TABLES,
    create_legacy_db,
    dump_schema,
    file_sha256,
    has_table,
    insert_approval,
    insert_event,
    insert_intervention,
    insert_row_with_id,
    journal,
    make_settings,
    pragma_value,
    seed_dataset,
    table_columns,
    table_rows,
)

MIGRATIONS = load_migrations(MIGRATIONS_DIR)
LATEST = MIGRATIONS[-1].version
NEXT = LATEST + 1  # première version libre (migrations injectées)
ALL_LABELS = [m.label for m in MIGRATIONS]
ALL_VERSIONS = list(range(1, LATEST + 1))


def _fingerprint(path: Path) -> str:
    conn = sqlite3.connect(str(path))
    try:
        return schema_fingerprint(conn)
    finally:
        conn.close()


def _exec(path: Path, *statements: str, foreign_keys: bool = True) -> None:
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute(f"PRAGMA foreign_keys = {'ON' if foreign_keys else 'OFF'}")
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


@pytest.fixture
def legacy_with_data(tmp_path: Path):
    """Base historique (non versionnée) contenant un jeu de données complet."""
    path = tmp_path / "legacy.db"
    ids: dict[str, str] = {}
    create_legacy_db(path, seed=lambda conn: ids.update(seed_dataset(conn)))
    return path, ids


def _assert_untouched(path: Path, digest: str, tmp_path: Path) -> None:
    assert file_sha256(path) == digest, "la base a été modifiée"
    assert pragma_value(path, "user_version") == 0
    assert not has_table(path, "schema_migrations")
    backups = tmp_path / "backups"
    assert not backups.exists() or not any(backups.iterdir()), "sauvegarde inattendue"


# -- base neuve ------------------------------------------------------------------------


def test_latest_version_constant_matches_files():
    assert ALL_LABELS == ["0001_initial", "0002_integrity_hardening", "0003_event_management",
                          "0004_events_append_only", "0005_evidence_management",
                          "0006_approval_tracking"]
    assert LATEST == len(MIGRATIONS) == 6


def test_fresh_database_reaches_latest_version(tmp_path):
    db = Database(make_settings(tmp_path))
    report = db.initialize()
    assert report.state_before == "fresh"
    assert report.applied == ALL_LABELS
    assert report.backup is None
    assert pragma_value(db.db_path, "user_version") == LATEST
    rows = journal(db.db_path)
    assert [r[0] for r in rows] == ALL_VERSIONS
    assert [r[5] for r in rows] == [0] * LATEST  # pas de baseline


def test_fresh_database_creates_no_backup(tmp_path):
    Database(make_settings(tmp_path)).initialize()
    assert not (tmp_path / "backups").exists()


def test_initialize_is_idempotent(tmp_path):
    db = Database(make_settings(tmp_path))
    db.initialize()
    before = journal(db.db_path)
    report = db.initialize()
    assert report.applied == [] and report.state_before == "managed"
    assert journal(db.db_path) == before  # applied_at inchangé


def test_journal_records_sha256_of_migration_files(tmp_path):
    db = Database(make_settings(tmp_path))
    db.initialize()
    rows = journal(db.db_path)
    assert len(rows) == len(MIGRATIONS)
    for (version, name, checksum, schema_hash, _, _), migration in zip(rows, MIGRATIONS):
        path = migration.path
        expected = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        assert checksum == expected == file_checksum(path)
        assert path.name == f"{version:04d}_{name}.sql"
        assert len(schema_hash) == 64
    assert journal(db.db_path)[-1][3] == _fingerprint(db.db_path)


# -- base historique : autorisation, sauvegarde, données, convergence --------------------


def test_legacy_upgrade_requires_explicit_authorization(tmp_path, legacy_with_data):
    path, _ = legacy_with_data
    digest = file_sha256(path)
    with pytest.raises(MigrationRequiredError, match="--confirm"):
        Database(make_settings(tmp_path, "legacy.db")).initialize()
    _assert_untouched(path, digest, tmp_path)


def test_legacy_upgrade_preserves_all_data(tmp_path, legacy_with_data):
    path, ids = legacy_with_data
    legacy_columns = table_columns(path)
    before = table_rows(path, legacy_columns)
    assert all(before[t] for t in TABLES), "le jeu de test doit remplir les 7 tables"

    report = Database(make_settings(tmp_path, "legacy.db")).initialize(allow_upgrade=True)

    assert report.state_before == "legacy"
    assert report.baseline_adopted is True
    assert report.applied == ALL_LABELS[1:]
    # chaque ligne, chaque colonne d'origine, valeurs inchangées
    assert table_rows(path, legacy_columns) == before
    rows = journal(path)
    assert [(r[0], r[5]) for r in rows] == [(1, 1)] + [(v, 0) for v in ALL_VERSIONS[1:]]
    assert pragma_value(path, "user_version") == LATEST
    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_legacy_upgrade_creates_verified_backup(tmp_path, legacy_with_data):
    path, _ = legacy_with_data
    before = table_rows(path)
    report = Database(make_settings(tmp_path, "legacy.db")).initialize(allow_upgrade=True)

    backup = report.backup
    assert backup is not None and backup.path.exists()
    assert backup.path.parent == tmp_path / "backups"
    assert backup.integrity == "ok"
    assert backup.sha256 == file_sha256(backup.path)
    assert table_rows(backup.path) == before  # contenu AVANT migration
    assert pragma_value(backup.path, "user_version") == 0
    assert not has_table(backup.path, "schema_migrations")
    assert backup.row_counts == {t: len(before[t]) for t in TABLES}


def test_upgraded_legacy_matches_fresh_database(tmp_path, legacy_with_data):
    path, _ = legacy_with_data
    Database(make_settings(tmp_path, "legacy.db")).initialize(allow_upgrade=True)
    fresh = Database(make_settings(tmp_path, "fresh.db"))
    fresh.initialize()

    assert _fingerprint(path) == _fingerprint(fresh.db_path)
    assert dump_schema(path) == dump_schema(fresh.db_path)
    assert journal(path)[-1][3] == journal(fresh.db_path)[-1][3]


def test_upgraded_legacy_enforces_new_constraints(tmp_path, legacy_with_data):
    path, ids = legacy_with_data
    db = Database(make_settings(tmp_path, "legacy.db"))
    db.initialize(allow_upgrade=True)
    with pytest.raises(sqlite3.IntegrityError):  # H1
        with db.transaction() as conn:
            insert_row_with_id(conn, "interventions", None)
    with pytest.raises(sqlite3.IntegrityError):  # H2
        with db.transaction() as conn:
            conn.execute("DELETE FROM interventions WHERE id = ?", (ids["i1"],))
    with pytest.raises(sqlite3.IntegrityError):  # H3
        with db.transaction() as conn:
            insert_approval(conn, ids["i2"], event_id=ids["e1"])
    assert table_rows(path)["interventions"]  # rien n'a été supprimé


def test_legacy_with_null_id_is_refused_without_modification(tmp_path):
    path = create_legacy_db(
        tmp_path / "legacy.db",
        seed=lambda conn: (seed_dataset(conn), insert_row_with_id(conn, "interventions", None)),
    )
    digest = file_sha256(path)
    with pytest.raises(MigrationPrecheckError, match="H1") as info:
        Database(make_settings(tmp_path, "legacy.db")).initialize(allow_upgrade=True)
    assert info.value.violations[0][0] == "interventions"
    _assert_untouched(path, digest, tmp_path)


@pytest.mark.parametrize("blank_table", ["events", "evidences", "report_corrections"])
def test_legacy_with_blank_child_id_is_refused(tmp_path, blank_table):
    path = create_legacy_db(
        tmp_path / "legacy.db",
        seed=lambda conn: insert_row_with_id(conn, blank_table, "  "),
    )
    digest = file_sha256(path)
    with pytest.raises(MigrationPrecheckError) as info:
        Database(make_settings(tmp_path, "legacy.db")).initialize(allow_upgrade=True)
    assert info.value.violations[0][0] == blank_table
    _assert_untouched(path, digest, tmp_path)


def test_legacy_with_cross_intervention_reference_is_refused(tmp_path):
    ids: dict[str, str] = {}

    def seed(conn):
        ids.update(seed_dataset(conn))
        ids["bad"] = insert_approval(conn, ids["i2"], event_id=ids["e1"])

    path = create_legacy_db(tmp_path / "legacy.db", seed=seed)
    digest = file_sha256(path)
    with pytest.raises(MigrationPrecheckError, match="H3") as info:
        Database(make_settings(tmp_path, "legacy.db")).initialize(allow_upgrade=True)
    assert ("approvals", ids["bad"]) in [(v[0], v[1]) for v in info.value.violations]
    _assert_untouched(path, digest, tmp_path)


def test_legacy_with_orphan_reference_is_refused(tmp_path):
    def seed(conn):
        conn.execute("PRAGMA foreign_keys = OFF")
        insert_event(conn, "intervention-disparue")

    path = create_legacy_db(tmp_path / "legacy.db", seed=seed)
    digest = file_sha256(path)
    with pytest.raises(MigrationPrecheckError, match="orpheline"):
        Database(make_settings(tmp_path, "legacy.db")).initialize(allow_upgrade=True)
    _assert_untouched(path, digest, tmp_path)


def test_legacy_with_unknown_schema_is_refused(tmp_path):
    path = create_legacy_db(
        tmp_path / "legacy.db",
        seed=lambda conn: conn.execute("ALTER TABLE interventions ADD COLUMN notes TEXT"),
    )
    digest = file_sha256(path)
    with pytest.raises(LegacySchemaMismatchError):
        Database(make_settings(tmp_path, "legacy.db")).initialize(allow_upgrade=True)
    _assert_untouched(path, digest, tmp_path)


def test_backup_failure_aborts_migration(tmp_path, legacy_with_data):
    path, _ = legacy_with_data
    digest = file_sha256(path)
    (tmp_path / "backups").write_text("ceci est un fichier, pas un dossier")
    with pytest.raises(BackupError):
        Database(make_settings(tmp_path, "legacy.db")).initialize(allow_upgrade=True)
    assert file_sha256(path) == digest
    assert not has_table(path, "schema_migrations")


# -- base versionnée en retard ------------------------------------------------------------


def test_managed_database_with_pending_migration_requires_authorization(tmp_path, migrations_copy):
    parked = tmp_path / "parked"
    parked.mkdir()
    later = [p for p in migrations_copy.iterdir() if not p.name.startswith("0001_")]
    for path in later:
        path.rename(parked / path.name)

    settings = make_settings(tmp_path, migrations_dir=migrations_copy)
    # Base versionnée en v1. On n'appelle pas initialize() : sa vérification
    # finale contrôle la parité avec les modèles ACTUELS (dernière version), ce
    # qui n'a pas de sens pour une base volontairement intermédiaire.
    v1 = Database(settings)
    runner = MigrationRunner(v1)
    conn = v1.open_connection()
    try:
        assert runner._create_fresh(conn, runner.migrations) is True
    finally:
        conn.close()
    assert [r[0] for r in journal(settings.db_path)] == [1]
    with Database(settings).transaction() as conn:
        seed_dataset(conn)
    legacy_columns = table_columns(settings.db_path)
    before = table_rows(settings.db_path, legacy_columns)

    for path in later:
        (parked / path.name).rename(path)
    with pytest.raises(MigrationRequiredError):
        Database(settings).initialize()
    assert pragma_value(settings.db_path, "user_version") == 1

    report = Database(settings).initialize(allow_upgrade=True)
    assert report.applied == ALL_LABELS[1:]
    assert report.backup is not None and report.backup.integrity == "ok"
    assert table_rows(settings.db_path, legacy_columns) == before


# -- échecs pendant l'exécution : ROLLBACK complet -------------------------------------


def test_failing_migration_is_fully_rolled_back(tmp_path, migrations_copy):
    settings = make_settings(tmp_path, migrations_dir=migrations_copy)
    db = Database(settings)
    db.initialize()
    with db.transaction() as conn:
        seed_dataset(conn)
    before = table_rows(db.db_path)
    (migrations_copy / f"{NEXT:04d}_broken.sql").write_text(
        "CREATE TABLE t3 (x TEXT);\n"
        "INSERT INTO interventions (id, title, target_ip, operator, created_at, updated_at)\n"
        "  VALUES ('x', 't', '1', 'o', 'x', 'x');\n"
        "INSERT INTO table_inexistante VALUES (1);\n",
        encoding="utf-8",
    )
    with pytest.raises(MigrationExecutionError) as info:
        Database(settings).initialize(allow_upgrade=True)
    assert info.value.version == NEXT and info.value.index == 2
    assert not has_table(db.db_path, "t3")
    assert table_rows(db.db_path) == before
    assert pragma_value(db.db_path, "user_version") == LATEST
    assert [r[0] for r in journal(db.db_path)] == ALL_VERSIONS


def test_migration_creating_orphan_is_rejected_by_foreign_key_check(tmp_path, migrations_copy):
    settings = make_settings(tmp_path, migrations_dir=migrations_copy)
    Database(settings).initialize()
    (migrations_copy / f"{NEXT:04d}_orphan.sql").write_text(
        "-- @foreign_keys: off\n"
        "INSERT INTO events (id, intervention_id, source, ts_utc, type, actor, description,\n"
        "  created_at) VALUES ('e-orphan', 'absente', 'manual', 'x', 'recon', 'a', 'd', 'x');\n",
        encoding="utf-8",
    )
    with pytest.raises(MigrationExecutionError, match="foreign_key_check"):
        Database(settings).initialize(allow_upgrade=True)
    assert table_rows(settings.db_path)["events"] == []
    assert pragma_value(settings.db_path, "user_version") == LATEST


# -- intégrité des fichiers et cohérence du schéma ------------------------------------


def test_modified_applied_migration_is_refused(tmp_path, migrations_copy):
    settings = make_settings(tmp_path, migrations_dir=migrations_copy)
    Database(settings).initialize()
    target = migrations_copy / "0002_integrity_hardening.sql"
    target.write_bytes(target.read_bytes() + b"\n-- modification apres application\n")
    with pytest.raises(MigrationChecksumError, match="0002_integrity_hardening"):
        Database(settings).initialize()
    with pytest.raises(MigrationChecksumError):
        MigrationRunner(Database(settings)).verify_schema()


def test_line_ending_conversion_does_not_change_checksum(tmp_path, migrations_copy):
    settings = make_settings(tmp_path, migrations_dir=migrations_copy)
    Database(settings).initialize()
    for path in migrations_copy.glob("*.sql"):
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    Database(settings).initialize()  # pas de faux refus après conversion CRLF


def test_database_newer_than_code_is_refused(db):
    _exec(
        db.db_path,
        "INSERT INTO schema_migrations (version, name, checksum, schema_hash, applied_at, "
        f"execution_ms) VALUES ({NEXT}, 'futur', '{'0' * 64}', '{'0' * 64}', 'x', 0)",
        f"PRAGMA user_version = {NEXT}",
    )
    with pytest.raises(SchemaVersionError):
        db.initialize()


def test_user_version_desync_is_detected(db):
    _exec(db.db_path, "PRAGMA user_version = 1")
    with pytest.raises(SchemaConsistencyError, match="user_version"):
        db.initialize()


def test_manual_schema_drift_is_detected(db):
    _exec(db.db_path, "ALTER TABLE interventions ADD COLUMN notes TEXT")
    with pytest.raises(SchemaDriftError):
        db.initialize()


def test_dropped_trigger_is_detected_as_drift(db):
    _exec(db.db_path, "DROP TRIGGER evidences_no_delete")
    with pytest.raises(SchemaDriftError):
        db.initialize()


def test_foreign_key_violation_is_detected_by_verification(db):
    with db.transaction() as conn:
        parent = insert_intervention(conn)
    _exec(
        db.db_path,
        "INSERT INTO events (id, intervention_id, source, ts_utc, type, actor, description, "
        "created_at) VALUES ('e-orphan', 'absente', 'manual', 'x', 'recon', 'a', 'd', 'x')",
        foreign_keys=False,
    )
    with pytest.raises(SchemaConsistencyError, match="foreign_key_check"):
        db.initialize()
    assert parent


def test_models_match_tables(db):
    conn = sqlite3.connect(str(db.db_path))
    try:
        assert check_model_parity(conn) == []
    finally:
        conn.close()


def test_schema_matches_golden_snapshot(db):
    assert dump_schema(db.db_path) == SNAPSHOT.read_text(encoding="utf-8"), (
        f"Le schéma a changé : vérifiez la migration puis régénérez {SNAPSHOT.name}"
    )


# -- concurrence -----------------------------------------------------------------------


def test_concurrent_initialization_applies_each_migration_once(tmp_path):
    settings = make_settings(tmp_path)
    barrier = threading.Barrier(4)
    errors: list[BaseException] = []

    def worker():
        barrier.wait()
        try:
            Database(settings).initialize()
        except BaseException as exc:  # noqa: BLE001 - collecté pour l'assertion
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert [r[0] for r in journal(settings.db_path)] == ALL_VERSIONS


# -- chargement et découpage des fichiers ------------------------------------------------


@pytest.mark.parametrize(
    "setup,match",
    [
        (lambda d: (d / "0002_integrity_hardening.sql").rename(d / f"{NEXT:04d}_integrity_hardening.sql"),
         "contiguës|Précontrôle"),
        (lambda d: (d / "0002_autre.sql").write_text("SELECT 1;"), "double"),
        (lambda d: (d / "3_mauvais_nom.sql").write_text("SELECT 1;"), "inattendu"),
        (lambda d: (d / "notes.txt").write_text("x"), "inattendu"),
        (lambda d: (d / "0009_x.precheck.sql").write_text("SELECT 1;"), "sans migration"),
        (lambda d: (d / f"{NEXT:04d}_incomplet.sql").write_text("CREATE TABLE x (a TEXT"), "incomplète"),
    ],
    ids=["trou", "doublon", "mauvais-nom", "fichier-etranger", "precheck-orphelin", "sql-incomplet"],
)
def test_invalid_migration_files_are_rejected(migrations_copy, setup, match):
    setup(migrations_copy)
    with pytest.raises(MigrationFileError, match=match):
        load_migrations(migrations_copy)


def test_split_statements_handles_triggers_and_comments():
    script = (
        "-- commentaire ; avec point-virgule\n"
        "CREATE TABLE p (id TEXT);\n\n"
        "CREATE TRIGGER t BEFORE DELETE ON p\n"
        "BEGIN\n"
        "    SELECT RAISE(ABORT, 'interdit; vraiment');\n"
        "END;\n"
        "-- commentaire final\n"
    )
    statements = split_statements(script)
    assert len(statements) == 2
    assert statements[1].startswith("CREATE TRIGGER") and statements[1].endswith("END;")


def test_foreign_keys_directive_detected():
    migrations = load_migrations(MIGRATIONS_DIR)
    # 0004 ne crée que des triggers : pas de reconstruction, FK actives.
    assert [m.foreign_keys_off for m in migrations] == [False, True, True, False, False, True]
    assert migrations[1].precheck_sql is not None
    assert migrations[2].precheck_sql is not None
    assert migrations[3].precheck_sql is None
    assert migrations[4].precheck_sql is not None
    assert migrations[5].precheck_sql is None


# -- CLI -------------------------------------------------------------------------------


def test_cli_status_and_apply_require_confirmation(tmp_path, monkeypatch, capsys, legacy_with_data):
    from database.migrate import main

    path, _ = legacy_with_data
    monkeypatch.setenv("PENTAGI_MONITOR_DB", str(path))
    monkeypatch.setenv("PENTAGI_MONITOR_BACKUP_DIR", str(tmp_path / "backups"))
    digest = file_sha256(path)

    assert main(["status"]) == 0
    assert "legacy" in capsys.readouterr().out
    assert main(["apply"]) == 2  # sans --confirm : refus
    assert "--confirm" in capsys.readouterr().err
    _assert_untouched(path, digest, tmp_path)

    assert main(["apply", "--confirm"]) == 0
    out = capsys.readouterr().out
    assert f"0 -> {LATEST}" in out and "Sauvegarde" in out
    assert main(["status"]) == 0
    assert f"{LATEST} / {LATEST}" in capsys.readouterr().out
