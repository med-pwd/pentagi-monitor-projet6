"""Synthèse d'une intervention pour la page Overview (sans Streamlit)."""
from __future__ import annotations

from dataclasses import dataclass, field

from database.connection import Database
from database.errors import InterventionNotFoundError
from database.repositories.event_repository import EventFilter, EventRepository
from database.repositories.import_batch_repository import ImportBatchRepository
from database.repositories.intervention_repository import InterventionRepository
from models.event import Event
from models.intervention import Intervention
from services.approval_service import ApprovalService, ApprovalSummary
from services.evidence_service import EvidenceService


@dataclass(frozen=True)
class OverviewStats:
    intervention: Intervention
    events_total: int
    events_imported: int
    events_by_status: dict[str, int]
    imports_total: int
    imports_with_problems: int
    approvals: ApprovalSummary
    evidences_total: int
    evidences_verified: int
    evidences_broken_chain: list[str] = field(default_factory=list)

    @property
    def alerts(self) -> list[str]:
        """Points qui demandent l'attention de l'opérateur."""
        alerts = []
        if self.evidences_total > self.evidences_verified:
            alerts.append(f"{self.evidences_total - self.evidences_verified} preuve(s) non vérifiée(s) "
                          "ou à l'intégrité non confirmée.")
        if self.evidences_broken_chain:
            alerts.append("Chaîne de conservation NON intègre : " + ", ".join(self.evidences_broken_chain))
        if self.approvals.actions_without_decision:
            alerts.append(f"{self.approvals.actions_without_decision} action(s) sans décision consignée.")
        if self.imports_with_problems:
            alerts.append(f"{self.imports_with_problems} import(s) en échec ou avec erreurs.")
        return alerts


def build_overview(db: Database, intervention_id: str) -> OverviewStats:
    intervention = InterventionRepository(db).get_by_id(intervention_id)
    if intervention is None:
        raise InterventionNotFoundError(intervention_id)
    events = EventRepository(db)
    by_status = {s: events.count(EventFilter(intervention_id=intervention_id, statuses=(s,)))
                 for s in Event.STATUSES}
    batches = ImportBatchRepository(db).list(intervention_id, limit=10_000)
    evidence_service = EvidenceService(db)
    evidences = evidence_service.list(intervention_id)
    broken = [e.reference or e.id[:8] for e in evidences
              if not evidence_service.verify_chain(e.id).ok]
    return OverviewStats(
        intervention=intervention,
        events_total=sum(by_status.values()),
        events_imported=events.count(EventFilter(intervention_id=intervention_id, origin="import")),
        events_by_status=by_status,
        imports_total=len(batches),
        imports_with_problems=sum(b.status != "completed" for b in batches),
        approvals=ApprovalService(db).summary(intervention_id),
        evidences_total=len(evidences),
        evidences_verified=sum(e.verified for e in evidences),
        evidences_broken_chain=broken,
    )
