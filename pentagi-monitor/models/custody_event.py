"""Modèle : CustodyEvent (une entrée du journal de garde d'une preuve).

Le journal est APPEND-ONLY et CHAÎNÉ : ``entry_hash`` est le SHA-256 du
contenu canonique de l'entrée, qui inclut ``previous_hash`` (empreinte de
l'entrée précédente). Toute modification ou suppression d'une entrée — même
après contournement des triggers — rompt la chaîne et devient détectable.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import ClassVar

from models.common import (
    new_id,
    require,
    require_choice,
    require_non_empty,
    require_sha256,
    require_utc_timestamp,
    require_uuid,
    utc_now,
)


@dataclass
class CustodyEvent:
    evidence_id: str
    intervention_id: str
    seq: int
    action: str
    actor: str
    ts_utc: str
    entry_hash: str
    holder: str | None = None
    sha256_observed: str | None = None
    details: str | None = None  # JSON canonique
    previous_hash: str | None = None
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=utc_now)

    ACTIONS: ClassVar[tuple[str, ...]] = (
        "collected",            # collecte sur le terrain (Kali) : qui, quand, d'où
        "registered",           # dépôt dans le coffre : empreinte calculée et vérifiée
        "verified",             # vérification d'intégrité réussie
        "verification_failed",  # vérification d'intégrité échouée (ou fichier absent)
        "accessed",             # consultation du fichier
        "exported",             # copie vérifiée remise hors du coffre
        "transferred",          # changement de détenteur
        "linked",               # association à un événement ou un constat
        "note",                 # observation libre
    )

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        require_uuid(self.id, "id")
        require_uuid(self.evidence_id, "evidence_id")
        require_uuid(self.intervention_id, "intervention_id")
        require(isinstance(self.seq, int) and not isinstance(self.seq, bool) and self.seq >= 1,
                "Le champ 'seq' doit être un entier >= 1.")
        require_choice(self.action, self.ACTIONS, "action")
        require_non_empty(self.actor, "actor")
        require_utc_timestamp(self.ts_utc, "ts_utc")
        require_sha256(self.entry_hash, "entry_hash")
        if self.sha256_observed is not None:
            require_sha256(self.sha256_observed, "sha256_observed")
        require((self.seq == 1) == (self.previous_hash is None),
                "Seule la première entrée (seq = 1) n'a pas d'empreinte précédente.")
        if self.previous_hash is not None:
            require_sha256(self.previous_hash, "previous_hash")

    # -- chaînage -------------------------------------------------------------------

    @staticmethod
    def compute_hash(*, previous_hash: str | None, evidence_id: str, intervention_id: str,
                     seq: int, action: str, actor: str, ts_utc: str, holder: str | None,
                     sha256_observed: str | None, details: str | None) -> str:
        payload = json.dumps(
            [previous_hash or "", evidence_id, intervention_id, seq, action, actor, ts_utc,
             holder, sha256_observed, details],
            ensure_ascii=False, separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def expected_hash(self) -> str:
        return self.compute_hash(
            previous_hash=self.previous_hash, evidence_id=self.evidence_id,
            intervention_id=self.intervention_id, seq=self.seq, action=self.action,
            actor=self.actor, ts_utc=self.ts_utc, holder=self.holder,
            sha256_observed=self.sha256_observed, details=self.details,
        )

    @property
    def details_dict(self) -> dict:
        return json.loads(self.details) if self.details else {}
