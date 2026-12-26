"""Service de gestion des preuves numériques (M4) et de la chaîne de conservation.

Chaque opération sur une preuve ajoute une entrée au journal de garde
(custody_events), chaînée par hachage, dans la MÊME transaction que
l'opération elle-même : il n'existe pas d'opération sans trace.

Opérations : enregistrement (collected + registered), vérification
(verified / verification_failed), consultation (accessed), transfert de garde
(transferred), export vérifié (exported), association à un événement ou à un
constat (linked), note (note).
"""
from __future__ import annotations

import io
import mimetypes
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePath
from typing import Any, BinaryIO, Callable, Iterable

from database.connection import Database
from database.errors import (
    DuplicateEvidenceError,
    EvidenceIntegrityError,
    EvidenceNotFoundError,
    InterventionNotFoundError,
)
from database.repositories.custody_repository import CustodyRepository
from database.repositories.evidence_repository import EvidenceLinkRepository, EvidenceRepository
from models.common import new_id, require_non_empty, require_uuid
from models.custody_event import CustodyEvent
from models.evidence import Evidence
from models.evidence_link import EvidenceEventLink, EvidenceFindingLink
from services.evidence_store import EvidenceStore, FileCheck
from services.normalization import canonical_json, format_utc, normalize_timestamp

Clock = Callable[[], datetime]

ACTION_LABELS = {
    "collected": "Collecte", "registered": "Dépôt au coffre", "verified": "Vérification OK",
    "verification_failed": "Vérification ÉCHOUÉE", "accessed": "Consultation",
    "exported": "Export vérifié", "transferred": "Transfert de garde",
    "linked": "Association", "note": "Note",
}


@dataclass(frozen=True)
class ChainCheck:
    ok: bool
    entries: int
    problems: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class VerificationReport:
    evidence: Evidence
    file: FileCheck
    chain: ChainCheck
    entry: CustodyEvent

    @property
    def ok(self) -> bool:
        return self.file.ok and self.chain.ok


@dataclass(frozen=True)
class ExportResult:
    path: Path
    sha256: str
    entry: CustodyEvent


def _normalize_sha(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    text = str(value).strip().lower()
    if len(text) != 64 or any(c not in "0123456789abcdef" for c in text):
        raise ValueError("L'empreinte attendue doit être un SHA-256 hexadécimal (64 caractères).")
    return text


class EvidenceService:
    def __init__(self, db: Database, *, store: EvidenceStore | None = None,
                 clock: Clock | None = None) -> None:
        self._db = db
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.store = store or EvidenceStore(db.settings.evidence_dir)
        self.evidences = EvidenceRepository(db)
        self.links = EvidenceLinkRepository(db)
        self.custody = CustodyRepository(db)

    def _now(self) -> str:
        return format_utc(self._clock())

    # -- enregistrement ------------------------------------------------------------------

    def register_file(self, intervention_id: str, source_path: Path, **metadata: Any) -> Evidence:
        source_path = Path(source_path)
        if not source_path.is_file():
            raise FileNotFoundError(f"Fichier de preuve introuvable : {source_path}")
        with open(source_path, "rb") as handle:
            return self._register(intervention_id, handle, metadata.pop("original_name", source_path.name),
                                  **metadata)

    def register_bytes(self, intervention_id: str, data: bytes, original_name: str,
                       **metadata: Any) -> Evidence:
        return self._register(intervention_id, io.BytesIO(data), original_name, **metadata)

    def _register(
        self,
        intervention_id: str,
        stream: BinaryIO,
        original_name: str,
        *,
        description: str,
        source_ref: str,
        collected_at: Any,
        collected_by: str,
        registered_by: str,
        tool: str | None = None,
        mime: str | None = None,
        expected_sha256: str | None = None,
        event_ids: Iterable[str] = (),
    ) -> Evidence:
        """Dépose une preuve dans le coffre et ouvre sa chaîne de conservation.

        ``expected_sha256`` : empreinte calculée au moment de la collecte (ex.
        ``sha256sum`` sur Kali). Si elle diffère du fichier reçu, la preuve est
        REFUSÉE (altération pendant le transfert) et rien n'est conservé.
        """
        require_uuid(intervention_id, "intervention_id")
        for name, value in (("description", description), ("source_ref", source_ref),
                            ("collected_by", collected_by), ("registered_by", registered_by)):
            require_non_empty(value, name)
        original_name = PurePath(str(original_name)).name.strip()
        require_non_empty(original_name, "original_name")
        collected_ts = normalize_timestamp(collected_at, now=self._clock())
        expected = _normalize_sha(expected_sha256)
        event_ids = list(dict.fromkeys(event_ids))
        self._require_intervention(intervention_id)

        evidence_id = new_id()
        relative_path = self.store.relative_path_for(intervention_id, evidence_id, original_name)
        stored = self.store.store_stream(stream, relative_path)
        try:
            if expected is not None and expected != stored.sha256:
                raise EvidenceIntegrityError(
                    "Empreinte du fichier reçu différente de l'empreinte relevée à la collecte : "
                    "preuve refusée (altération possible pendant le transfert).",
                    expected=expected, observed=stored.sha256)
            with self._db.transaction(immediate=True) as conn:
                self._require_intervention(intervention_id, conn)
                existing = self.evidences.find_by_sha256(intervention_id, stored.sha256, conn)
                if existing is not None:
                    raise DuplicateEvidenceError(
                        f"Ce contenu est déjà enregistré comme preuve {existing.reference or existing.id}.",
                        existing.id)
                now = self._now()
                evidence = Evidence(
                    id=evidence_id, intervention_id=intervention_id,
                    reference=self.evidences.next_reference(intervention_id, conn),
                    description=description.strip(), source_ref=source_ref.strip(),
                    collected_at=collected_ts, sha256=stored.sha256, file_path=relative_path,
                    original_name=original_name, file_size=stored.size,
                    mime=mime or mimetypes.guess_type(original_name)[0],
                    tool=(tool or "").strip() or None, collected_by=collected_by.strip(),
                    verified=True, created_at=now,
                )
                self.evidences.add(evidence, conn)
                self.custody.append(
                    conn, evidence_id=evidence_id, intervention_id=intervention_id,
                    action="collected", actor=evidence.collected_by, ts_utc=collected_ts,
                    holder=evidence.collected_by,
                    details=canonical_json({"source_ref": evidence.source_ref, "tool": evidence.tool,
                                            "sha256_at_collection": expected}),
                )
                self.custody.append(
                    conn, evidence_id=evidence_id, intervention_id=intervention_id,
                    action="registered", actor=registered_by.strip(), ts_utc=now,
                    holder=registered_by.strip(), sha256_observed=stored.sha256,
                    details=canonical_json({"stored_path": relative_path, "original_name": original_name,
                                            "size": stored.size, "reference": evidence.reference,
                                            "collection_hash_matched": expected is not None}),
                )
                for event_id in event_ids:
                    self._link_event(conn, evidence, event_id, registered_by.strip(),
                                     "associée lors de l'enregistrement")
            return evidence
        except BaseException:
            self.store.discard_new(relative_path)  # aucune preuve enregistrée : aucune copie gardée
            raise

    # -- vérification ----------------------------------------------------------------------

    def verify(self, evidence_id: str, actor: str) -> VerificationReport:
        """Recalcule l'empreinte du fichier ET de la chaîne ; trace le résultat."""
        require_non_empty(actor, "actor")
        evidence = self.get(evidence_id)
        file_check = self.store.check(evidence.file_path, evidence.sha256)
        chain = self.verify_chain(evidence_id)
        ok = file_check.ok and chain.ok
        with self._db.transaction(immediate=True) as conn:
            entry = self.custody.append(
                conn, evidence_id=evidence.id, intervention_id=evidence.intervention_id,
                action="verified" if ok else "verification_failed", actor=actor.strip(),
                ts_utc=self._now(), sha256_observed=file_check.observed,
                details=canonical_json({"file_status": file_check.status, "message": file_check.message,
                                        "chain_ok": chain.ok, "chain_problems": chain.problems}),
            )
            self.evidences.set_verified(evidence.id, ok, conn)
        evidence.verified = ok
        return VerificationReport(evidence, file_check, chain, entry)

    def verify_all(self, intervention_id: str, actor: str) -> list[VerificationReport]:
        self._require_intervention(intervention_id)
        return [self.verify(e.id, actor) for e in self.evidences.list_by_intervention(intervention_id)]

    def verify_chain(self, evidence_id: str) -> ChainCheck:
        """Recalcule tout le chaînage du journal de garde de la preuve."""
        evidence = self.get(evidence_id)
        entries = self.custody.list_by_evidence(evidence_id)
        problems: list[str] = []
        if not entries:
            return ChainCheck(False, 0, ["aucune entrée de garde (preuve antérieure à M4)"])
        previous_hash = None
        for expected_seq, entry in enumerate(entries, start=1):
            if entry.seq != expected_seq:
                problems.append(f"séquence rompue : entrée {entry.seq} au lieu de {expected_seq}")
            if entry.previous_hash != previous_hash:
                problems.append(f"entrée {entry.seq} : chaînage incorrect")
            if entry.entry_hash != entry.expected_hash():
                problems.append(f"entrée {entry.seq} : contenu modifié (empreinte d'entrée invalide)")
            if (entry.evidence_id, entry.intervention_id) != (evidence.id, evidence.intervention_id):
                problems.append(f"entrée {entry.seq} : rattachée à une autre preuve")
            previous_hash = entry.entry_hash
        registered = [e for e in entries if e.action == "registered"]
        if registered and registered[0].sha256_observed != evidence.sha256.lower():
            problems.append("l'empreinte enregistrée au dépôt ne correspond plus à la preuve")
        return ChainCheck(not problems, len(entries), problems)

    # -- garde -------------------------------------------------------------------------------

    def record_access(self, evidence_id: str, actor: str, purpose: str) -> CustodyEvent:
        require_non_empty(purpose, "purpose")
        return self._append(evidence_id, "accessed", actor, details={"purpose": purpose.strip()})

    def transfer(self, evidence_id: str, actor: str, new_holder: str, reason: str) -> CustodyEvent:
        require_non_empty(new_holder, "new_holder")
        require_non_empty(reason, "reason")
        return self._append(evidence_id, "transferred", actor, holder=new_holder.strip(),
                            details={"from": self.current_holder(evidence_id), "reason": reason.strip()})

    def add_note(self, evidence_id: str, actor: str, text: str) -> CustodyEvent:
        require_non_empty(text, "text")
        return self._append(evidence_id, "note", actor, details={"note": text.strip()})

    def current_holder(self, evidence_id: str) -> str | None:
        holders = [e.holder for e in self.custody.list_by_evidence(evidence_id) if e.holder]
        return holders[-1] if holders else None

    def export(self, evidence_id: str, destination_dir: Path, actor: str, purpose: str) -> ExportResult:
        """Copie vérifiée hors du coffre ; refusée si l'intégrité n'est pas confirmée."""
        require_non_empty(actor, "actor")
        require_non_empty(purpose, "purpose")
        evidence = self.get(evidence_id)
        check = self.store.check(evidence.file_path, evidence.sha256)
        if not check.ok:
            self.verify(evidence_id, actor)  # trace l'échec et retire la marque « vérifiée »
            raise EvidenceIntegrityError(f"Export refusé : {check.message}", evidence.sha256, check.observed)
        name = f"{evidence.reference or evidence.id}_{evidence.original_name or PurePath(evidence.file_path).name}"
        path, digest = self.store.export(evidence.file_path, destination_dir, evidence.sha256, name)
        entry = self._append(evidence_id, "exported", actor, sha256_observed=digest,
                             details={"destination": str(path), "purpose": purpose.strip()})
        return ExportResult(path, digest, entry)

    # -- associations -------------------------------------------------------------------------

    def link_event(self, evidence_id: str, event_id: str, actor: str, reason: str | None = None) -> EvidenceEventLink:
        require_non_empty(actor, "actor")
        evidence = self.get(evidence_id)
        with self._db.transaction(immediate=True) as conn:
            return self._link_event(conn, evidence, event_id, actor.strip(), reason)

    def _link_event(self, conn: sqlite3.Connection, evidence: Evidence, event_id: str, actor: str,
                    reason: str | None) -> EvidenceEventLink:
        require_uuid(event_id, "event_id")
        if self.links.event_link_exists(evidence.id, event_id, conn):
            raise ValueError("Cette preuve est déjà associée à cet événement.")
        found = conn.execute("SELECT intervention_id FROM events WHERE id = ?", (event_id,)).fetchone()
        if found is None or found[0] != evidence.intervention_id:
            raise ValueError("Événement inexistant ou rattaché à une autre intervention.")
        link = EvidenceEventLink(evidence_id=evidence.id, event_id=event_id,
                                 intervention_id=evidence.intervention_id, linked_by=actor,
                                 reason=reason, linked_at=self._now())
        self.links.add_event_link(link, conn)
        self.custody.append(conn, evidence_id=evidence.id, intervention_id=evidence.intervention_id,
                            action="linked", actor=actor, ts_utc=link.linked_at,
                            details=canonical_json({"event_id": event_id, "reason": reason}))
        return link

    def link_finding(self, evidence_id: str, finding_id: str, actor: str,
                     reason: str | None = None) -> EvidenceFindingLink:
        require_non_empty(actor, "actor")
        require_uuid(finding_id, "finding_id")
        evidence = self.get(evidence_id)
        with self._db.transaction(immediate=True) as conn:
            if self.links.finding_link_exists(evidence.id, finding_id, conn):
                raise ValueError("Cette preuve est déjà associée à ce constat.")
            found = conn.execute("SELECT intervention_id FROM findings WHERE id = ?", (finding_id,)).fetchone()
            if found is None or found[0] != evidence.intervention_id:
                raise ValueError("Constat inexistant ou rattaché à une autre intervention.")
            link = EvidenceFindingLink(evidence_id=evidence.id, finding_id=finding_id,
                                       intervention_id=evidence.intervention_id, linked_by=actor.strip(),
                                       reason=reason, linked_at=self._now())
            self.links.add_finding_link(link, conn)
            self.custody.append(conn, evidence_id=evidence.id, intervention_id=evidence.intervention_id,
                                action="linked", actor=actor.strip(), ts_utc=link.linked_at,
                                details=canonical_json({"finding_id": finding_id, "reason": reason}))
            return link

    # -- lecture -------------------------------------------------------------------------------

    def get(self, evidence_id: str) -> Evidence:
        evidence = self.evidences.get_by_id(evidence_id)
        if evidence is None:
            raise EvidenceNotFoundError(evidence_id)
        return evidence

    def resolve_reference(self, intervention_id: str, reference: str) -> Evidence | None:
        """« P-04 » -> preuve (pour valider les références citées dans un rapport)."""
        text = (reference or "").strip().upper()
        if not text:
            return None
        return self.evidences.get_by_reference(intervention_id, text)

    def list(self, intervention_id: str) -> list[Evidence]:
        return self.evidences.list_by_intervention(intervention_id)

    def chain(self, evidence_id: str) -> list[CustodyEvent]:
        self.get(evidence_id)
        return self.custody.list_by_evidence(evidence_id)

    # -- registre (livrable 2) --------------------------------------------------------------------

    def custody_register_markdown(self, intervention_id: str) -> str:
        """Registre des preuves + journal de garde, au format du livrable 2."""
        self._require_intervention(intervention_id)
        evidences = self.list(intervention_id)
        by_id = {e.id: e for e in evidences}

        def cell(value: Any) -> str:
            return str(value if value not in (None, "") else "—").replace("|", "\\|").replace("\n", " ")

        lines = [
            "## Registre des preuves", "",
            "| ID | Description | Type | Source (IP / chemin) | Date & heure (UTC) | Collecté par "
            "| Outil / agent | SHA-256 | Stockage | Dernière vérification |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for e in evidences:
            last = [c for c in self.custody.list_by_evidence(e.id)
                    if c.action in ("verified", "verification_failed", "registered")]
            status = (f"{ACTION_LABELS[last[-1].action]} ({last[-1].ts_utc})" if last else "jamais")
            lines.append("| " + " | ".join(cell(v) for v in (
                e.reference or e.id[:8], e.description, e.mime, e.source_ref, e.collected_at,
                e.collected_by, e.tool, f"`{e.sha256}`", e.file_path, status)) + " |")
        lines += ["", "## Journal de garde", "",
                  "| Date (UTC) | Événement | Preuve | Personne | Détenteur | Détails | Empreinte d'entrée |",
                  "|---|---|---|---|---|---|---|"]
        for c in self.custody.list_by_intervention(intervention_id):
            evidence = by_id.get(c.evidence_id)
            details = c.details_dict
            summary = "; ".join(f"{k}={v}" for k, v in details.items() if v not in (None, "", []))
            lines.append("| " + " | ".join(cell(v) for v in (
                c.ts_utc, ACTION_LABELS[c.action], evidence.reference if evidence else c.evidence_id[:8],
                c.actor, c.holder, summary, f"`{c.entry_hash[:16]}…`")) + " |")
        return "\n".join(lines) + "\n"

    # -- outils ---------------------------------------------------------------------------------

    def _append(self, evidence_id: str, action: str, actor: str, *, holder: str | None = None,
                sha256_observed: str | None = None, details: dict | None = None) -> CustodyEvent:
        require_non_empty(actor, "actor")
        evidence = self.get(evidence_id)
        with self._db.transaction(immediate=True) as conn:
            return self.custody.append(
                conn, evidence_id=evidence.id, intervention_id=evidence.intervention_id,
                action=action, actor=actor.strip(), ts_utc=self._now(), holder=holder,
                sha256_observed=sha256_observed,
                details=canonical_json(details) if details is not None else None,
            )

    def _require_intervention(self, intervention_id: str, conn: sqlite3.Connection | None = None) -> None:
        sql = "SELECT 1 FROM interventions WHERE id = ?"
        if conn is not None:
            found = conn.execute(sql, (intervention_id,)).fetchone()
        else:
            with self._db.connection() as own:
                found = own.execute(sql, (intervention_id,)).fetchone()
        if found is None:
            raise InterventionNotFoundError(intervention_id)
