"""CLI de migration du schéma.

    python -m database.migrate status            # diagnostic, lecture seule
    python -m database.migrate apply --confirm   # migre (sauvegarde vérifiée d'abord)

La base ciblée est celle de la configuration (PENTAGI_MONITOR_DB / .env).
Sans --confirm, « apply » refuse d'agir sur une base existante.
"""
from __future__ import annotations

import argparse
import sys

from core.config import get_settings
from database.connection import Database
from database.errors import MigrationError
from database.migrator import MigrationRunner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m database.migrate")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="Afficher l'état du schéma (lecture seule).")
    apply = sub.add_parser("apply", help="Appliquer les migrations en attente.")
    apply.add_argument(
        "--confirm", action="store_true",
        help="Autoriser explicitement la montée de version d'une base existante.",
    )
    args = parser.parse_args(argv)

    database = Database(get_settings())
    runner = MigrationRunner(database)
    try:
        if args.command == "status":
            status = runner.status()
            print(f"Base          : {database.db_path}")
            print(f"État          : {status.state}")
            print(f"Version       : {status.current_version} / {status.latest_version}")
            print("En attente    : " + (", ".join(m.label for m in status.pending) or "aucune"))
            for entry in status.journal:
                flag = " (baseline)" if entry.baseline else ""
                print(f"  - {entry.version:04d}_{entry.name}{flag} appliquée le {entry.applied_at} "
                      f"sha256={entry.checksum[:12]}…")
            return 0

        report = runner.migrate(allow_upgrade=args.confirm)
        print(f"Base          : {database.db_path}")
        print(f"Version       : {report.from_version} -> {report.to_version}")
        if report.baseline_adopted:
            print("Baseline      : 0001 adoptée (base historique conforme)")
        print("Appliquées    : " + (", ".join(report.applied) or "aucune"))
        if report.backup:
            print(f"Sauvegarde    : {report.backup.path}")
            print(f"  sha256      : {report.backup.sha256}")
            print(f"  intégrité   : {report.backup.integrity}")
            print(f"  lignes      : {report.backup.row_counts}")
        print("Vérification  : OK (user_version, journal, checksums, empreinte, FK, modèles)")
        return 0
    except MigrationError as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
