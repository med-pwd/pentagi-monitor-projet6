"""Logique de la page Evidence Management (sans Streamlit)."""
from __future__ import annotations

import os
import stat

from services import evidence_view as view
from services.evidence_service import EvidenceService
from tests.helpers import create_intervention, fixed_clock


def test_rows_and_summaries(db):
    intervention = create_intervention(db)
    service = EvidenceService(db, clock=fixed_clock)
    evidence = service.register_bytes(
        intervention, b"preuve fictive", "p.txt", description="d", source_ref="s",
        collected_at="2026-12-01T09:00:00Z", collected_by="m2", registered_by="m3")
    rows = view.evidence_rows([evidence], {evidence.id: "m3"})
    assert rows[0]["Référence"] == "P-01" and rows[0]["Intégrité"] == "Vérifiée"
    assert rows[0]["Détenteur actuel"] == "m3"
    custody = view.custody_rows(service.chain(evidence.id))
    assert [r["Opération"] for r in custody] == ["Collecte", "Dépôt au coffre"]
    assert view.chain_summary(service.verify_chain(evidence.id))[0] == "success"
    assert view.verification_summary(service.verify(evidence.id, "a"))[0] == "success"
    path = service.store.resolve(evidence.file_path)
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    path.write_bytes(b"x")
    level, message = view.verification_summary(service.verify(evidence.id, "a"))
    assert level == "error" and "EMPREINTE DIFFÉRENTE" in message
