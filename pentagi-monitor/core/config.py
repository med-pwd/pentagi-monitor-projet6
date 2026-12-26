"""Configuration centralisée du projet.

Les valeurs sont lues depuis les variables d'environnement (chargées depuis un
fichier .env via python-dotenv). Aucun secret n'est stocké dans le code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Charge .env s'il existe (sans écraser les variables déjà définies dans l'environnement).
load_dotenv()

# Racine du projet = dossier parent de « core/ ».
PROJECT_ROOT: Path = Path(__file__).resolve().parents[1]


def _resolve_path(env_key: str, default: Path) -> Path:
    """Résout un chemin depuis une variable d'environnement, sinon une valeur par défaut.

    Un chemin relatif est résolu par rapport à la racine du projet.
    """
    raw = os.getenv(env_key)
    candidate = Path(raw).expanduser() if raw else default
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    return candidate


MIGRATIONS_DIR: Path = PROJECT_ROOT / "database" / "migrations"


@dataclass(frozen=True)
class Settings:
    """Paramètres immuables de l'application.

    ``schema_path`` est OBSOLÈTE et ignoré : le schéma est désormais défini par
    les migrations numérotées de ``migrations_dir``. Le champ est conservé à sa
    position pour ne pas casser les appels positionnels existants.
    ``backup_dir`` vaut par défaut ``<dossier de la base>/backups``.
    """

    db_path: Path
    schema_path: Path | None
    evidence_dir: Path
    reports_dir: Path
    migrations_dir: Path = MIGRATIONS_DIR
    backup_dir: Path | None = None
    # Périmètre autorisé (réseaux CIDR). Vide = pas de restriction configurée.
    allowed_targets: tuple[str, ...] = ()


def get_settings() -> Settings:
    """Construit les paramètres à partir de l'environnement courant."""
    backup_raw = os.getenv("PENTAGI_MONITOR_BACKUP_DIR")
    return Settings(
        db_path=_resolve_path("PENTAGI_MONITOR_DB", PROJECT_ROOT / "data" / "monitor.db"),
        schema_path=None,
        evidence_dir=_resolve_path("PENTAGI_MONITOR_EVIDENCE_DIR", PROJECT_ROOT / "evidence"),
        reports_dir=_resolve_path("PENTAGI_MONITOR_REPORTS_DIR", PROJECT_ROOT / "reports"),
        backup_dir=_resolve_path("PENTAGI_MONITOR_BACKUP_DIR", Path()) if backup_raw else None,
        allowed_targets=tuple(
            t.strip() for t in os.getenv("PENTAGI_MONITOR_ALLOWED_TARGETS", "").split(",") if t.strip()
        ),
    )
