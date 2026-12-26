"""Suivi des décisions humaines (M5) et journal des actions (livrable 1).

Règles
* Une décision est une TRACE D'AUDIT (pas une autorisation technique) et ne
  se modifie jamais : une correction AJOUTE une décision qui remplace la
  précédente, avec son motif ; l'historique complet reste consultable.
* Une seule décision en vigueur par événement. Une décision peut exister sans
  événement : action proposée puis refusée, donc jamais exécutée.
* Un point d'approbation (approuvée / refusée) exige un motif.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from database.connection import Database
from database.errors import (
    ApprovalConflictError,
    ApprovalNotFoundError,
    InterventionNotFoundError,
)
from database.repositories.approval_repository import ApprovalRepository
from database.repositories.evidence_repository import EvidenceLinkRepository, EvidenceRepository
from database.repositories.intervention_repository import InterventionRepository
from models.approval import Approval
from models.common import require_non_empty, require_uuid
from services.event_service import EventService
from services.normalization import format_utc, normalize_timestamp

Clock = Callable[[], datetime]
_UNCHANGED: Any = object()

# Valeurs canoniques + libellés du journal des actions (Approuvée / Refusée / N/A).
DECISION_ALIASES = {
    "approved": "approved", "approuvée": "approved", "approuvee": "approved", "approuvé": "approved",
    "refused": "refused", "refusée": "refused", "refusee": "refused", "refusé": "refused",
    "na": "na", "n/a": "na",
}
DECISION_LABELS = {"approved": "Approuvée", "refused": "Refusée", "na": "N/A"}
PHASE_LABELS = {
    "recon": "Reconnaissance", "tool_call": "Appel d'outil", "exploit": "Exploitation",
    "post_exploit": "Post-exploitation", "approval": "Approbation", "finding": "Constat",
    "report": "Rapport", "other": "Autre",
}
RESULT_LABELS = {"success": "succès", "failure": "échec", "partial": "partiel",
                 "blocked": "bloqué", "unknown": "—"}


def normalize_decision(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text not in DECISION_ALIASES:
        raise ValueError(f"Décision invalide {value!r} : attendu approuvée, refusée ou N/A.")
    return DECISION_ALIASES[text]


@dataclass(frozen=True)
class JournalRow:
    """Une ligne du journal des actions (livrable 1)."""

    number: int
    ts_utc: str
    phase: str
    action: str
    approval_point: bool
    decision: str
    reason: str
    result: str
    evidence_refs: tuple[str, ...]
    event_id: str | None
    approval_id: str | None
    corrected: bool


@dataclass(frozen=True)
class ApprovalSummary:
    actions: int
    approval_points: int
    approved: int
    refused: int
    not_applicable: int
    corrections: int
    actions_without_decision: int
    refused_actions: list[JournalRow] = field(default_factory=list)


class ApprovalService:
    def __init__(self, db: Database, *, clock: Clock | None = None) -> None:
        self._db = db
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.approvals = ApprovalRepository(db)

    # -- écriture -------------------------------------------------------------------------

    def record_decision(
        self,
        intervention_id: str,
        *,
        proposed_action: str,
        decision: str,
        decided_by: str,
        decided_at: Any,
        reason: str | None = None,
        event_id: str | None = None,
    ) -> Approval:
        """Consigne une décision humaine (ApprovalConflictError si l'événement en a déjà une)."""
        require_uuid(intervention_id, "intervention_id")
        approval = self._build(intervention_id, proposed_action=proposed_action, decision=decision,
                               decided_by=decided_by, decided_at=decided_at, reason=reason,
                               event_id=event_id)
        with self._db.transaction(immediate=True) as conn:
            self._require_intervention(intervention_id, conn)
            self._check_event(approval, conn)
            self.approvals.add(approval, conn)
        return approval

    def correct(
        self,
        approval_id: str,
        *,
        corrected_by: str,
        correction_reason: str,
        proposed_action: Any = _UNCHANGED,
        decision: Any = _UNCHANGED,
        decided_by: Any = _UNCHANGED,
        decided_at: Any = _UNCHANGED,
        reason: Any = _UNCHANGED,
        event_id: Any = _UNCHANGED,
    ) -> Approval:
        """Corrige une décision EN VIGUEUR en ajoutant une décision qui la remplace."""
        require_non_empty(corrected_by, "corrected_by")
        require_non_empty(correction_reason, "correction_reason")
        with self._db.transaction(immediate=True) as conn:
            old = self.approvals.get_by_id(approval_id, conn)
            if old is None:
                raise ApprovalNotFoundError(approval_id)
            newer = self.approvals.superseded_by(old.id, conn)
            if newer is not None:
                raise ApprovalConflictError(
                    "Cette décision a déjà été corrigée : corrigez la version en vigueur.", newer.id)

            def pick(value: Any, current: Any) -> Any:
                return current if value is _UNCHANGED else value

            new = self._build(
                old.intervention_id,
                proposed_action=pick(proposed_action, old.proposed_action),
                decision=pick(decision, old.decision),
                decided_by=pick(decided_by, old.decided_by),
                decided_at=pick(decided_at, old.decided_at),
                reason=pick(reason, old.reason),
                event_id=pick(event_id, old.event_id),
            )
            fields = ("proposed_action", "decision", "decided_by", "decided_at", "reason", "event_id")
            if all(getattr(new, f) == getattr(old, f) for f in fields):
                raise ValueError("La correction ne modifie aucun champ de la décision.")
            new.supersedes_id = old.id
            new.correction_reason = correction_reason.strip()
            self._check_event(new, conn, replacing=old)
            self.approvals.add(new, conn)
        return new

    def _build(self, intervention_id: str, *, proposed_action: str, decision: str, decided_by: str,
               decided_at: Any, reason: str | None, event_id: str | None) -> Approval:
        decision = normalize_decision(decision)
        reason = (reason or "").strip() or None
        if decision in ("approved", "refused") and reason is None:
            raise ValueError("Un point d'approbation (approuvée / refusée) exige un motif.")
        require_non_empty(proposed_action, "proposed_action")
        require_non_empty(decided_by, "decided_by")
        return Approval(
            intervention_id=intervention_id, event_id=event_id or None,
            proposed_action=str(proposed_action).strip(), decision=decision,
            decided_by=str(decided_by).strip(),
            decided_at=normalize_timestamp(decided_at, now=self._clock()),
            reason=reason, created_at=format_utc(self._clock()),
        )

    def _check_event(self, approval: Approval, conn: sqlite3.Connection,
                     replacing: Approval | None = None) -> None:
        if approval.event_id is None:
            return
        found = conn.execute("SELECT intervention_id FROM events WHERE id = ?",
                             (approval.event_id,)).fetchone()
        if found is None or found[0] != approval.intervention_id:
            raise ValueError("Événement inexistant ou rattaché à une autre intervention.")
        current = self.approvals.effective_for_event(approval.event_id, conn)
        if current is not None and (replacing is None or current.id != replacing.id):
            raise ApprovalConflictError(
                "Une décision est déjà en vigueur pour cet événement : utilisez une correction.",
                current.id)

    # -- lecture -------------------------------------------------------------------------

    def get(self, approval_id: str) -> Approval:
        approval = self.approvals.get_by_id(approval_id)
        if approval is None:
            raise ApprovalNotFoundError(approval_id)
        return approval

    def effective(self, intervention_id: str) -> list[Approval]:
        return self.approvals.list_by_intervention(intervention_id)

    def history(self, approval_id: str) -> list[Approval]:
        """Toutes les versions de la décision, de la plus ancienne à celle en vigueur."""
        current = self.get(approval_id)
        chain = [current]
        while chain[0].supersedes_id:
            chain.insert(0, self.get(chain[0].supersedes_id))
        while (newer := self.approvals.superseded_by(chain[-1].id)) is not None:
            chain.append(newer)
        return chain

    # -- journal des actions (livrable 1) ---------------------------------------------------

    def journal_rows(self, intervention_id: str) -> list[JournalRow]:
        self._require_intervention(intervention_id)
        events = EventService(self._db).timeline(intervention_id)
        effective = self.effective(intervention_id)
        by_event = {a.event_id: a for a in effective if a.event_id}
        corrected = {a.id for a in effective if a.supersedes_id}
        evidences = {e.id: e for e in EvidenceRepository(self._db).list_by_intervention(intervention_id)}
        links = EvidenceLinkRepository(self._db)

        entries: list[tuple[str, dict]] = []
        for event in events:
            approval = by_event.get(event.id)
            refs = tuple(sorted(
                evidences[l.evidence_id].reference or l.evidence_id[:8]
                for l in links.evidences_for_event(event.id) if l.evidence_id in evidences))
            entries.append((event.ts_utc, dict(
                phase=PHASE_LABELS.get(event.type, event.type), action=event.description,
                approval=approval, result=RESULT_LABELS.get(event.status, event.status),
                refs=refs, event_id=event.id)))
        for approval in effective:
            if approval.event_id is None:
                result = "bloqué (non exécutée)" if approval.decision == "refused" else "—"
                entries.append((approval.decided_at, dict(
                    phase="—", action=approval.proposed_action, approval=approval,
                    result=result, refs=(), event_id=None)))

        def instant(ts: str) -> datetime:
            return datetime.fromisoformat(ts.replace("Z", "+00:00"))

        rows = []
        for number, (ts, e) in enumerate(sorted(entries, key=lambda x: instant(x[0])), start=1):
            approval: Approval | None = e["approval"]
            rows.append(JournalRow(
                number=number, ts_utc=ts, phase=e["phase"], action=e["action"],
                approval_point=bool(approval and approval.is_approval_point),
                decision=DECISION_LABELS[approval.decision] if approval else "non consignée",
                reason=(approval.reason or "—") if approval else "—",
                result=e["result"], evidence_refs=e["refs"], event_id=e["event_id"],
                approval_id=approval.id if approval else None,
                corrected=bool(approval and approval.id in corrected),
            ))
        return rows

    def summary(self, intervention_id: str) -> ApprovalSummary:
        rows = self.journal_rows(intervention_id)
        effective = self.effective(intervention_id)
        with self._db.connection() as conn:
            corrections = conn.execute(
                "SELECT COUNT(*) FROM approvals WHERE intervention_id = ? AND supersedes_id IS NOT NULL",
                (intervention_id,)).fetchone()[0]
        return ApprovalSummary(
            actions=len(rows),
            approval_points=sum(a.is_approval_point for a in effective),
            approved=sum(a.decision == "approved" for a in effective),
            refused=sum(a.decision == "refused" for a in effective),
            not_applicable=sum(a.decision == "na" for a in effective),
            corrections=corrections,
            actions_without_decision=sum(r.approval_id is None for r in rows),
            refused_actions=[r for r in rows if r.decision == "Refusée"],
        )

    def journal_markdown(self, intervention_id: str) -> str:
        """Livrable 1 généré à partir des données : informations, journal, synthèse."""
        intervention = InterventionRepository(self._db).get_by_id(intervention_id)
        if intervention is None:
            raise InterventionNotFoundError(intervention_id)
        rows = self.journal_rows(intervention_id)
        summary = self.summary(intervention_id)

        def cell(value: Any) -> str:
            return str(value if value not in (None, "") else "—").replace("|", "\\|").replace("\n", " ")

        lines = [
            "# Journal des actions de l'agent", "",
            "| Champ | Valeur |", "|---|---|",
            f"| Opérateur (superviseur) | {cell(intervention.operator)} |",
            f"| Agent utilisé | {cell(intervention.agent)} |",
            f"| LLM | {cell(intervention.llm)} |",
            f"| Cible | `{cell(intervention.target_ip)}` |",
            f"| Début (UTC) | {cell(intervention.started_at)} |",
            f"| Fin (UTC) | {cell(intervention.ended_at)} |",
            "", "## Journal", "",
            "| # | Heure (UTC) | Phase | Action | Type | Décision | Motif de la décision | Résultat | Preuve (ID) |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            kind = "🔐 approbation" if r.approval_point else "⚙️ auto"
            decision = r.decision + (" (corrigée)" if r.corrected else "")
            lines.append("| " + " | ".join(cell(v) for v in (
                r.number, r.ts_utc, r.phase, r.action, kind, decision, r.reason, r.result,
                ", ".join(r.evidence_refs))) + " |")
        lines += ["", "## Synthèse des points d'approbation 🔐", "",
                  "| # action | Action | Décision | Motif |", "|---|---|---|---|"]
        for r in rows:
            if r.approval_point:
                lines.append("| " + " | ".join(cell(v) for v in (r.number, r.action, r.decision, r.reason)) + " |")
        lines += ["",
                  f"**Nombre total d'actions :** {summary.actions}  ",
                  f"**Dont points d'approbation :** {summary.approval_points} "
                  f"**(approuvées : {summary.approved} / refusées : {summary.refused})**  ",
                  f"**Actions sans décision consignée :** {summary.actions_without_decision}  ",
                  f"**Corrections de décisions :** {summary.corrections}", ""]
        return "\n".join(lines)

    def _require_intervention(self, intervention_id: str, conn: sqlite3.Connection | None = None) -> None:
        sql = "SELECT 1 FROM interventions WHERE id = ?"
        if conn is not None:
            found = conn.execute(sql, (intervention_id,)).fetchone()
        else:
            with self._db.connection() as own:
                found = own.execute(sql, (intervention_id,)).fetchone()
        if found is None:
            raise InterventionNotFoundError(intervention_id)
