"""Cycle de vie des interventions (M5) : création dans le périmètre, statuts.

Statuts : planned -> running -> completed | aborted ; planned -> aborted.
``started_at`` / ``ended_at`` sont posés automatiquement (UTC) aux transitions.
Si ``Settings.allowed_targets`` est configuré, l'IP cible doit appartenir à
l'un de ces réseaux (garde-fou de périmètre : « 1 IP autorisée »).
"""
from __future__ import annotations

import ipaddress
from datetime import datetime, timezone
from typing import Callable

from database.connection import Database
from database.errors import InterventionNotFoundError, InterventionTransitionError, TargetOutOfScopeError
from database.repositories.intervention_repository import InterventionRepository
from models.intervention import Intervention
from services.normalization import format_utc

Clock = Callable[[], datetime]

TRANSITIONS = {
    ("planned", "running"): "started_at",
    ("running", "completed"): "ended_at",
    ("running", "aborted"): "ended_at",
    ("planned", "aborted"): "ended_at",
}
STATUS_LABELS = {"planned": "Planifiée", "running": "En cours", "completed": "Terminée",
                 "aborted": "Interrompue"}


class InterventionService:
    def __init__(self, db: Database, *, clock: Clock | None = None) -> None:
        self._db = db
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.repository = InterventionRepository(db)
        try:
            self._scope = tuple(ipaddress.ip_network(t, strict=False) for t in db.settings.allowed_targets)
        except ValueError as exc:
            raise ValueError(f"PENTAGI_MONITOR_ALLOWED_TARGETS invalide : {exc}") from None

    @property
    def scope(self) -> tuple[str, ...]:
        return tuple(str(n) for n in self._scope)

    def check_target(self, target_ip: str) -> str:
        """IP normalisée, ou erreur si invalide / hors périmètre configuré."""
        try:
            address = ipaddress.ip_address(str(target_ip).strip())
        except ValueError:
            raise ValueError(f"Adresse IP cible invalide : {target_ip!r}") from None
        if self._scope and not any(address in network for network in self._scope):
            raise TargetOutOfScopeError(
                f"Cible {address} hors du périmètre autorisé ({', '.join(self.scope)}).")
        return str(address)

    def create(self, *, title: str, target_ip: str, operator: str,
               agent: str = "PentAGI", llm: str = "Gemini") -> Intervention:
        intervention = Intervention(
            title=title.strip(), target_ip=self.check_target(target_ip), operator=operator.strip(),
            agent=(agent or "").strip() or "PentAGI", llm=(llm or "").strip() or "Gemini",
            created_at=format_utc(self._clock()), updated_at=format_utc(self._clock()),
        )
        return self.repository.create(intervention)

    def change_status(self, intervention_id: str, new_status: str) -> Intervention:
        intervention = self.repository.get_by_id(intervention_id)
        if intervention is None:
            raise InterventionNotFoundError(intervention_id)
        field = TRANSITIONS.get((intervention.status, new_status))
        if field is None:
            raise InterventionTransitionError(
                f"Transition non permise : {STATUS_LABELS.get(intervention.status, intervention.status)} "
                f"-> {STATUS_LABELS.get(new_status, new_status)}.")
        intervention.status = new_status
        setattr(intervention, field, format_utc(self._clock()))
        return self.repository.update(intervention)

    def start(self, intervention_id: str) -> Intervention:
        return self.change_status(intervention_id, "running")

    def complete(self, intervention_id: str) -> Intervention:
        return self.change_status(intervention_id, "completed")

    def abort(self, intervention_id: str) -> Intervention:
        return self.change_status(intervention_id, "aborted")
