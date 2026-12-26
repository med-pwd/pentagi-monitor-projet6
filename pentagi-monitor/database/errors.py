"""Exceptions de la couche base de données."""
from __future__ import annotations


class DatabaseError(RuntimeError):
    """Erreur de la couche base de données."""


# -- Repositories ---------------------------------------------------------------


class InterventionHasDependentsError(DatabaseError):
    """Suppression refusée : l'intervention possède encore des données liées (H2)."""

    def __init__(self, intervention_id: str, dependents: dict[str, int]) -> None:
        self.intervention_id = intervention_id
        self.dependents = {k: v for k, v in dependents.items() if v}
        detail = ", ".join(f"{table}={count}" for table, count in self.dependents.items())
        super().__init__(
            f"Suppression refusée : l'intervention {intervention_id} possède des "
            f"données liées ({detail or 'inconnues'}). Les traces d'audit ne sont "
            "jamais supprimées en cascade."
        )


# -- Migrations -----------------------------------------------------------------


class MigrationError(DatabaseError):
    """Erreur générique du moteur de migration."""


class MigrationFileError(MigrationError):
    """Fichiers de migration invalides (nommage, trou, doublon, fichier inattendu)."""


class MigrationChecksumError(MigrationError):
    """Une migration déjà appliquée a été modifiée depuis son application."""


class MigrationPrecheckError(MigrationError):
    """Des données existantes sont incompatibles avec la migration : rien n'a été modifié."""

    def __init__(self, version: int, name: str, violations: list[tuple]) -> None:
        self.version = version
        self.name = name
        self.violations = violations
        shown = "; ".join(" | ".join(str(c) for c in row) for row in violations[:20])
        more = f" (+{len(violations) - 20} autres)" if len(violations) > 20 else ""
        super().__init__(
            f"Précontrôle de la migration {version:04d}_{name} : "
            f"{len(violations)} ligne(s) incompatible(s), aucune modification effectuée. "
            f"Remédiation humaine requise : {shown}{more}"
        )


class MigrationExecutionError(MigrationError):
    """Échec pendant l'exécution d'une migration : la transaction a été annulée."""

    def __init__(self, version: int, name: str, index: int | None, statement: str | None,
                 cause: BaseException) -> None:
        self.version = version
        self.name = name
        self.index = index
        self.statement = statement
        self.cause = cause
        where = f"instruction n°{index + 1}" if index is not None else "contrôle final"
        excerpt = f" — « {statement[:120]} »" if statement else ""
        super().__init__(
            f"Échec de la migration {version:04d}_{name} ({where}){excerpt} : {cause}. "
            "ROLLBACK effectué : la base est restée à la version précédente."
        )


class MigrationRequiredError(MigrationError):
    """La base existante doit être migrée et la montée de version n'est pas autorisée."""


class BackupError(MigrationError):
    """La sauvegarde préalable à la migration a échoué ou n'est pas intègre."""


class SchemaVersionError(MigrationError):
    """La base est dans une version plus récente que celle connue du code."""


class LegacySchemaMismatchError(MigrationError):
    """Base historique (non versionnée) dont le schéma ne correspond pas à 0001."""


class UnknownSchemaStateError(MigrationError):
    """État de schéma non reconnu : aucune action automatique n'est tentée."""


class SchemaConsistencyError(MigrationError):
    """Incohérence entre user_version, schema_migrations, les fichiers ou les tables."""


class SchemaDriftError(SchemaConsistencyError):
    """Le schéma réel ne correspond plus à l'empreinte enregistrée (modification manuelle)."""


# -- Événements (M2) ---------------------------------------------------------------


class InterventionNotFoundError(DatabaseError, LookupError):
    """L'intervention référencée n'existe pas."""

    def __init__(self, intervention_id: str) -> None:
        self.intervention_id = intervention_id
        super().__init__(f"Intervention introuvable : {intervention_id}")


class DuplicateEventError(DatabaseError):
    """L'événement existe déjà (même external_id ou même contenu dans l'intervention)."""

    def __init__(self, message: str, existing_id: str | None = None) -> None:
        self.existing_id = existing_id
        super().__init__(message)


class ExternalIdConflictError(DuplicateEventError):
    """Un external_id déjà utilisé dans l'intervention arrive avec un contenu différent."""


# -- Preuves (M4) --------------------------------------------------------------------


class EvidenceError(DatabaseError):
    """Erreur de la gestion des preuves."""


class EvidenceNotFoundError(EvidenceError, LookupError):
    def __init__(self, evidence_id: str) -> None:
        self.evidence_id = evidence_id
        super().__init__(f"Preuve introuvable : {evidence_id}")


class DuplicateEvidenceError(EvidenceError):
    """Le même contenu (SHA-256) est déjà enregistré comme preuve dans l'intervention."""

    def __init__(self, message: str, existing_id: str | None = None) -> None:
        self.existing_id = existing_id
        super().__init__(message)


class EvidenceIntegrityError(EvidenceError):
    """Empreinte observée différente de l'empreinte attendue / enregistrée."""

    def __init__(self, message: str, expected: str | None = None, observed: str | None = None) -> None:
        self.expected = expected
        self.observed = observed
        super().__init__(message)


class EvidenceStoreError(EvidenceError):
    """Erreur du coffre de fichiers (chemin hors coffre, fichier absent, écriture)."""


# -- Décisions humaines (M5) ----------------------------------------------------------


class ApprovalNotFoundError(DatabaseError, LookupError):
    def __init__(self, approval_id: str) -> None:
        self.approval_id = approval_id
        super().__init__(f"Décision introuvable : {approval_id}")


class ApprovalConflictError(DatabaseError):
    """Décision déjà en vigueur pour l'événement, ou décision déjà corrigée."""

    def __init__(self, message: str, current_id: str | None = None) -> None:
        self.current_id = current_id
        super().__init__(message)


# -- Interventions (M5) --------------------------------------------------------------


class TargetOutOfScopeError(ValueError):
    """L'IP cible est hors du périmètre autorisé (PENTAGI_MONITOR_ALLOWED_TARGETS)."""


class InterventionTransitionError(ValueError):
    """Changement de statut d'intervention non permis."""
