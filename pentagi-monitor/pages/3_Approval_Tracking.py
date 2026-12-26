"""Page Streamlit « Approval Tracking » (M5) : décisions humaines et journal des actions.

Les décisions consignées sont des TRACES D'AUDIT : elles ne pilotent pas
PentAGI. Elles ne se modifient jamais ; une correction ajoute une nouvelle
version (historique complet conservé).
"""
from __future__ import annotations

import streamlit as st

from core.streamlit_db import require_database
from database.errors import DatabaseError
from database.repositories.intervention_repository import InterventionRepository
from services import approval_view as view
from services.approval_service import DECISION_LABELS, ApprovalService
from services.event_service import EventService

st.set_page_config(page_title="Approval Tracking — PentAGI Monitor", page_icon="🔐", layout="wide")
st.title("Approval Tracking")
st.caption("Décisions humaines (traces d'audit, pas des autorisations techniques) et journal des actions")

database = require_database()
service = ApprovalService(database)
interventions = InterventionRepository(database).get_all()
if not interventions:
    st.info("Aucune intervention enregistrée : créez-en une depuis la page d'accueil.")
    st.stop()

by_id = {i.id: i for i in interventions}
intervention_id = st.sidebar.selectbox(
    "Intervention", options=list(by_id),
    format_func=lambda i: f"{by_id[i].title} — {by_id[i].target_ip} ({i[:8]})")
operator = st.sidebar.text_input("Opérateur (pour la traçabilité)")

summary = service.summary(intervention_id)
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Actions", summary.actions)
c2.metric("Points d'approbation", summary.approval_points)
c3.metric("Approuvées", summary.approved)
c4.metric("Refusées", summary.refused)
c5.metric("Sans décision", summary.actions_without_decision)

tab_journal, tab_record, tab_correct = st.tabs(["Journal des actions", "Consigner une décision",
                                                "Corriger / historique"])

with tab_journal:
    rows = service.journal_rows(intervention_id)
    if rows:
        st.dataframe(view.journal_table(rows), use_container_width=True, hide_index=True)
    else:
        st.info("Aucune action ni décision pour cette intervention.")
    st.download_button("Télécharger le journal (livrable 1, Markdown)",
                       service.journal_markdown(intervention_id),
                       file_name=f"journal-actions-{intervention_id[:8]}.md", mime="text/markdown")

with tab_record:
    events = EventService(database).timeline(intervention_id)
    pending = [e for e in events if service.approvals.effective_for_event(e.id) is None]
    options = [None] + [e.id for e in pending]
    by_event = {e.id: e for e in pending}
    with st.form("record"):
        event_id = st.selectbox(
            "Événement concerné", options=options,
            format_func=lambda i: "Aucun (action proposée non exécutée)" if i is None
            else f"{by_event[i].ts_utc} · {by_event[i].description[:60]}")
        proposed = st.text_input("Action proposée par l'agent")
        decision = st.selectbox("Décision", list(DECISION_LABELS), format_func=DECISION_LABELS.get)
        reason = st.text_input("Motif de la décision (obligatoire si approuvée / refusée)")
        decided_at = st.text_input("Décidée le (ISO 8601 avec fuseau, ex. 2026-12-06T18:20:11Z)")
        submitted = st.form_submit_button("Consigner")
    if submitted:
        if not operator.strip():
            st.error("Renseignez l'opérateur dans la barre latérale.")
        else:
            try:
                action = proposed or (by_event[event_id].description if event_id else "")
                approval = service.record_decision(
                    intervention_id, proposed_action=action, decision=decision, decided_by=operator,
                    decided_at=decided_at, reason=reason, event_id=event_id)
                st.success(f"Décision consignée : {view.approval_label(approval)}")
            except (ValueError, DatabaseError) as exc:
                st.error(f"Décision refusée : {exc}")

with tab_correct:
    effective = service.effective(intervention_id)
    if not effective:
        st.info("Aucune décision en vigueur.")
    else:
        by_approval = {a.id: a for a in effective}
        chosen = st.selectbox("Décision en vigueur", options=list(by_approval),
                              format_func=lambda i: view.approval_label(by_approval[i]))
        st.dataframe(view.history_table(service.history(chosen)), use_container_width=True, hide_index=True)
        current = by_approval[chosen]
        with st.form("correct"):
            new_decision = st.selectbox("Nouvelle décision", list(DECISION_LABELS),
                                        index=list(DECISION_LABELS).index(current.decision),
                                        format_func=DECISION_LABELS.get)
            new_reason = st.text_input("Motif de la décision", value=current.reason or "")
            correction_reason = st.text_input("Motif de la CORRECTION (obligatoire)")
            corrected = st.form_submit_button("Enregistrer la correction")
        if corrected:
            if not operator.strip():
                st.error("Renseignez l'opérateur dans la barre latérale.")
            else:
                try:
                    service.correct(chosen, corrected_by=operator, correction_reason=correction_reason,
                                    decision=new_decision, reason=new_reason)
                    st.success("Correction ajoutée ; l'ancienne version reste dans l'historique.")
                except (ValueError, DatabaseError) as exc:
                    st.error(f"Correction refusée : {exc}")
