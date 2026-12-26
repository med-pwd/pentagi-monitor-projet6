"""Logique de présentation de la page Approval Tracking (sans Streamlit)."""
from __future__ import annotations

from typing import Any, Iterable

from models.approval import Approval
from services.approval_service import DECISION_LABELS, JournalRow


def journal_table(rows: Iterable[JournalRow]) -> list[dict[str, Any]]:
    return [{
        "#": r.number,
        "Heure (UTC)": r.ts_utc,
        "Phase": r.phase,
        "Action": r.action,
        "Type": "🔐 approbation" if r.approval_point else "⚙️ auto",
        "Décision": r.decision + (" (corrigée)" if r.corrected else ""),
        "Motif": r.reason,
        "Résultat": r.result,
        "Preuves": ", ".join(r.evidence_refs),
    } for r in rows]


def history_table(versions: Iterable[Approval]) -> list[dict[str, Any]]:
    rows = []
    versions = list(versions)
    for index, a in enumerate(versions, start=1):
        rows.append({
            "Version": index,
            "En vigueur": "oui" if index == len(versions) else "non (remplacée)",
            "Décision": DECISION_LABELS[a.decision],
            "Action proposée": a.proposed_action,
            "Décidée par": a.decided_by,
            "Décidée le (UTC)": a.decided_at,
            "Motif": a.reason or "—",
            "Motif de correction": a.correction_reason or "—",
            "Enregistrée le (UTC)": a.created_at,
        })
    return rows


def approval_label(a: Approval) -> str:
    return f"{a.decided_at} · {DECISION_LABELS[a.decision]} · {a.proposed_action[:60]}"
