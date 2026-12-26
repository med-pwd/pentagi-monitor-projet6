"""Logique de présentation de la page Evidence Management (sans Streamlit)."""
from __future__ import annotations

from typing import Any, Iterable

from models.custody_event import CustodyEvent
from models.evidence import Evidence
from services.evidence_service import ACTION_LABELS, ChainCheck, VerificationReport

FILE_STATUS_LABELS = {
    "ok": "Conforme", "mismatch": "EMPREINTE DIFFÉRENTE", "missing": "FICHIER ABSENT",
    "outside_vault": "Hors coffre (non vérifiable)", "unreadable": "Illisible",
}


def evidence_rows(evidences: Iterable[Evidence], holders: dict[str, str | None]) -> list[dict[str, Any]]:
    return [{
        "Référence": e.reference or "—",
        "Description": e.description,
        "Collectée le (UTC)": e.collected_at,
        "Collectée par": e.collected_by,
        "Outil / agent": e.tool or "",
        "Fichier d'origine": e.original_name or "",
        "Taille (octets)": e.file_size if e.file_size is not None else "",
        "SHA-256": e.sha256,
        "Intégrité": "Vérifiée" if e.verified else "Non vérifiée",
        "Détenteur actuel": holders.get(e.id) or "—",
        "id": e.id,
    } for e in evidences]


def custody_rows(entries: Iterable[CustodyEvent]) -> list[dict[str, Any]]:
    rows = []
    for c in entries:
        details = c.details_dict
        rows.append({
            "N°": c.seq,
            "Date (UTC)": c.ts_utc,
            "Opération": ACTION_LABELS.get(c.action, c.action),
            "Acteur": c.actor,
            "Détenteur": c.holder or "",
            "SHA-256 observé": c.sha256_observed or "",
            "Détails": "; ".join(f"{k}={v}" for k, v in details.items() if v not in (None, "", [])),
            "Empreinte d'entrée": c.entry_hash[:16] + "…",
        })
    return rows


def chain_summary(check: ChainCheck) -> tuple[str, str]:
    if check.ok:
        return "success", f"Chaîne de conservation intègre ({check.entries} entrée(s))."
    return "error", "Chaîne de conservation NON intègre : " + "; ".join(check.problems)


def verification_summary(report: VerificationReport) -> tuple[str, str]:
    ref = report.evidence.reference or report.evidence.id[:8]
    label = FILE_STATUS_LABELS.get(report.file.status, report.file.status)
    if report.ok:
        return "success", f"{ref} : intégrité confirmée — {label}, chaîne intègre."
    problems = "" if report.chain.ok else " Chaîne : " + "; ".join(report.chain.problems)
    return "error", f"{ref} : intégrité NON confirmée — {label}.{problems}"
