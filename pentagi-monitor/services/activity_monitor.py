"""Logique de présentation de la page Activity Monitor (sans dépendance Streamlit).

Tout ce qui est calculable est ici, pour être testé sans interface :
construction des filtres, lignes de chronologie, détails et provenance d'un
événement, résumé d'un import et historique des lots.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timezone
from typing import Any, Iterable, Mapping

from database.repositories.event_repository import EventFilter
from integrations.file_import import ImportReport
from models.event import Event
from models.import_batch import ImportBatch
from services.event_service import Provenance

TYPE_LABELS = {
    "recon": "Reconnaissance", "tool_call": "Appel d'outil", "exploit": "Exploitation",
    "post_exploit": "Post-exploitation", "approval": "Approbation", "finding": "Constat",
    "report": "Rapport", "other": "Autre",
}
STATUS_LABELS = {
    "success": "Succès", "failure": "Échec", "partial": "Partiel",
    "blocked": "Bloqué", "unknown": "Inconnu",
}
SOURCE_LABELS = {"manual": "Manuel", "api": "API", "db": "Base de données", "log": "Log"}
ORIGIN_LABELS = {"manual": "Saisie manuelle", "import": "Import de fichier"}
BATCH_STATUS_LABELS = {
    "completed": "Terminé",
    "completed_with_errors": "Terminé avec erreurs",
    "failed": "Échec",
}
DESCRIPTION_PREVIEW = 120


def date_range_to_utc(start: date | None, end: date | None) -> tuple[str | None, str | None]:
    """Dates calendaires (UTC) -> bornes incluses « début de journée » / « fin de journée »."""
    def fmt(moment: datetime) -> str:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"

    lower = fmt(datetime.combine(start, time.min, tzinfo=timezone.utc)) if start else None
    upper = fmt(datetime.combine(end, time(23, 59, 59, 999000), tzinfo=timezone.utc)) if end else None
    return lower, upper


def build_filter(
    *,
    intervention_id: str | None,
    start: date | None = None,
    end: date | None = None,
    sources: Iterable[str] = (),
    types: Iterable[str] = (),
    statuses: Iterable[str] = (),
    origin: str | None = None,
    text: str | None = None,
    limit: int | None = 1000,
    newest_first: bool = False,
) -> EventFilter:
    lower, upper = date_range_to_utc(start, end)
    criteria = EventFilter(
        intervention_id=intervention_id,
        sources=tuple(sources), types=tuple(types), statuses=tuple(statuses),
        origin=origin or None, start=lower, end=upper,
        text=(text or "").strip() or None, limit=limit, newest_first=newest_first,
    )
    criteria.validate()
    return criteria


def provenance_label(event: Event, batch: ImportBatch | None) -> str:
    if event.import_batch_id is None:
        return ORIGIN_LABELS["manual"]
    if batch is None:
        return f"Import (lot {event.import_batch_id[:8]}…), ligne {event.import_row}"
    return f"Import {batch.format.upper()} « {batch.file_name} », ligne {event.import_row}"


def _preview(text: str) -> str:
    return text if len(text) <= DESCRIPTION_PREVIEW else text[: DESCRIPTION_PREVIEW - 1] + "…"


def timeline_rows(events: Iterable[Event], batches: Mapping[str, ImportBatch]) -> list[dict[str, Any]]:
    """Lignes du tableau chronologique (libellés en français)."""
    rows = []
    for event in events:
        batch = batches.get(event.import_batch_id) if event.import_batch_id else None
        rows.append({
            "Horodatage (UTC)": event.ts_utc,
            "Type": TYPE_LABELS.get(event.type, event.type),
            "Statut": STATUS_LABELS.get(event.status, event.status),
            "Source": SOURCE_LABELS.get(event.source, event.source),
            "Provenance": provenance_label(event, batch),
            "Acteur": event.actor,
            "Description": _preview(event.description),
            "ID externe": event.external_id or "",
            "id": event.id,
        })
    return rows


def type_counts(events: Iterable[Event]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for event in events:
        label = TYPE_LABELS.get(event.type, event.type)
        counts[label] = counts.get(label, 0) + 1
    return counts


def event_details(event: Event, provenance: Provenance) -> dict[str, Any]:
    """Champs à afficher dans le panneau de détail d'un événement."""
    details: dict[str, Any] = {
        "Identifiant": event.id,
        "Intervention": event.intervention_id,
        "Horodatage (UTC)": event.ts_utc,
        "Type": TYPE_LABELS.get(event.type, event.type),
        "Statut": STATUS_LABELS.get(event.status, event.status),
        "Acteur": event.actor,
        "Description": event.description,
        "Source déclarée": SOURCE_LABELS.get(event.source, event.source),
        "ID externe": event.external_id or "—",
        "Provenance": provenance.label,
        "Enregistré le (UTC)": event.created_at,
        "Empreinte de contenu": event.content_hash or "— (antérieur à M2)",
    }
    if provenance.batch is not None:
        batch = provenance.batch
        details.update({
            "Fichier importé": batch.file_name,
            "SHA-256 du fichier": batch.file_sha256,
            "Importé par": batch.imported_by,
            "Importé le (UTC)": batch.started_at,
            "Ligne dans le fichier": event.import_row,
        })
    return details


def raw_for_display(provenance: Provenance) -> Any:
    """Enregistrement d'origine, prêt pour un affichage JSON."""
    if provenance.raw is None:
        return None
    if isinstance(provenance.raw, (dict, list)):
        return provenance.raw
    return {"raw (texte)": str(provenance.raw)}


def batch_rows(batches: Iterable[ImportBatch]) -> list[dict[str, Any]]:
    return [{
        "Début (UTC)": b.started_at,
        "Fichier": b.file_name,
        "Format": b.format.upper(),
        "Statut": BATCH_STATUS_LABELS.get(b.status, b.status),
        "Lignes": b.total_rows,
        "Insérés": b.inserted_count,
        "Doublons": b.duplicate_count,
        "Erreurs": b.error_count,
        "Importé par": b.imported_by,
        "SHA-256": b.file_sha256[:16] + "…",
        "id": b.id,
    } for b in batches]


def import_summary(report: ImportReport) -> tuple[str, str]:
    """(niveau, message) : niveau ∈ success | warning | error."""
    batch = report.batch
    parts = [
        f"{batch.inserted_count} inséré(s)",
        f"{batch.duplicate_count} doublon(s) ignoré(s)",
        f"{batch.error_count} ligne(s) rejetée(s)",
    ]
    message = f"Import « {batch.file_name} » — {BATCH_STATUS_LABELS[batch.status]} : " + ", ".join(parts) + "."
    if report.already_imported:
        message += f" Ce fichier (même SHA-256) avait déjà été importé {len(report.previous_imports)} fois."
    if batch.status == "failed":
        detail = batch.error_list[0]["message"] if batch.error_list else ""
        return "error", f"{message} {detail}".strip()
    if batch.status == "completed_with_errors":
        return "warning", message
    return "success", message


def errors_for_display(batch: ImportBatch) -> list[dict[str, Any]]:
    return [{
        "Ligne": e.get("row") if e.get("row") is not None else "—",
        "Champ": e.get("field", ""),
        "Erreur": e.get("message", ""),
    } for e in batch.error_list]


def pretty_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
