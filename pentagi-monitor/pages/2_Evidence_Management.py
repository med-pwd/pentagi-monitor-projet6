"""Page Streamlit « Evidence Management » (M4) : coffre de preuves et chaîne de conservation.

Aucune action vers PentAGI. Écritures possibles, toutes tracées dans le
journal de garde : dépôt d'une preuve, vérification, transfert de garde,
note, association à un événement. La logique testable est dans
services/evidence_service.py et services/evidence_view.py.
"""
from __future__ import annotations

import streamlit as st

from core.streamlit_db import require_database
from database.errors import DatabaseError
from database.repositories.intervention_repository import InterventionRepository
from services import evidence_view as view
from services.event_service import EventService
from services.evidence_service import EvidenceService

st.set_page_config(page_title="Evidence Management — PentAGI Monitor", page_icon="🔒", layout="wide")
st.title("Evidence Management")
st.caption("Coffre de preuves, empreintes SHA-256 et chaîne de conservation")

database = require_database()
service = EvidenceService(database)
interventions = InterventionRepository(database).get_all()
if not interventions:
    st.info("Aucune intervention enregistrée : créez d'abord une intervention.")
    st.stop()

by_id = {i.id: i for i in interventions}
intervention_id = st.sidebar.selectbox(
    "Intervention", options=list(by_id),
    format_func=lambda i: f"{by_id[i].title} — {by_id[i].target_ip} ({i[:8]})")
operator = st.sidebar.text_input("Opérateur (pour la traçabilité)")

evidences = service.list(intervention_id)
holders = {e.id: service.current_holder(e.id) for e in evidences}
col1, col2, col3 = st.columns(3)
col1.metric("Preuves", len(evidences))
col2.metric("Vérifiées", sum(e.verified for e in evidences))
col3.metric("Non vérifiées", sum(not e.verified for e in evidences))

tab_list, tab_detail, tab_register, tab_register_md = st.tabs(
    ["Registre", "Détail & chaîne de conservation", "Déposer une preuve", "Export du registre"])

with tab_list:
    if not evidences:
        st.info("Aucune preuve pour cette intervention.")
    else:
        st.dataframe(view.evidence_rows(evidences, holders), use_container_width=True, hide_index=True)
        if st.button("Vérifier l'intégrité de toutes les preuves", disabled=not operator.strip()):
            for report in service.verify_all(intervention_id, operator):
                level, message = view.verification_summary(report)
                getattr(st, level)(message)
        if not operator.strip():
            st.caption("Renseignez l'opérateur dans la barre latérale pour agir.")

with tab_detail:
    if not evidences:
        st.info("Aucune preuve à détailler.")
    else:
        by_evidence = {e.id: e for e in evidences}
        chosen = st.selectbox("Preuve", options=list(by_evidence),
                              format_func=lambda i: f"{by_evidence[i].reference or i[:8]} · {by_evidence[i].description[:60]}")
        evidence = by_evidence[chosen]
        st.markdown(f"**SHA-256 :** `{evidence.sha256}`  \n**Coffre :** `{evidence.file_path}`")
        level, message = view.chain_summary(service.verify_chain(evidence.id))
        getattr(st, level)(message)
        st.dataframe(view.custody_rows(service.chain(evidence.id)), use_container_width=True, hide_index=True)
        linked = service.links.events_for_evidence(evidence.id)
        st.caption(f"Événements associés : {len(linked)} · Constats associés : "
                   f"{len(service.links.findings_for_evidence(evidence.id))}")

        if operator.strip():
            c1, c2 = st.columns(2)
            with c1:
                if st.button("Vérifier cette preuve"):
                    level, message = view.verification_summary(service.verify(evidence.id, operator))
                    getattr(st, level)(message)
                with st.form("transfer"):
                    holder = st.text_input("Nouveau détenteur")
                    reason = st.text_input("Motif du transfert")
                    if st.form_submit_button("Transférer la garde"):
                        try:
                            service.transfer(evidence.id, operator, holder, reason)
                            st.success("Transfert consigné dans la chaîne de conservation.")
                        except (ValueError, DatabaseError) as exc:
                            st.error(str(exc))
            with c2:
                with st.form("note"):
                    note = st.text_area("Note de garde")
                    if st.form_submit_button("Ajouter la note"):
                        try:
                            service.add_note(evidence.id, operator, note)
                            st.success("Note consignée.")
                        except (ValueError, DatabaseError) as exc:
                            st.error(str(exc))
                events = EventService(database).timeline(intervention_id)
                if events:
                    with st.form("link"):
                        by_event = {e.id: e for e in events}
                        event_id = st.selectbox("Associer à un événement", options=list(by_event),
                                                format_func=lambda i: f"{by_event[i].ts_utc} · {by_event[i].description[:50]}")
                        link_reason = st.text_input("Motif de l'association")
                        if st.form_submit_button("Associer"):
                            try:
                                service.link_event(evidence.id, event_id, operator, link_reason or None)
                                st.success("Association consignée.")
                            except (ValueError, DatabaseError) as exc:
                                st.error(str(exc))

with tab_register:
    st.markdown("Le fichier est **copié** dans le coffre (l'original n'est pas modifié), haché en "
                "SHA-256, contre-vérifié puis passé en lecture seule. Si vous avez relevé "
                "l'empreinte lors de la collecte (`sha256sum`), indiquez-la : un écart refuse la preuve.")
    with st.form("register"):
        upload = st.file_uploader("Fichier de preuve")
        description = st.text_input("Description")
        source_ref = st.text_input("Source (IP / chemin)")
        collected_at = st.text_input("Date de collecte (ISO 8601 avec fuseau, ex. 2026-12-06T18:20:11Z)")
        collected_by = st.text_input("Collectée par")
        tool = st.text_input("Outil / agent (facultatif)")
        expected = st.text_input("SHA-256 relevé à la collecte (facultatif)")
        submitted = st.form_submit_button("Déposer dans le coffre")
    if submitted:
        if upload is None or not operator.strip():
            st.error("Choisissez un fichier et renseignez l'opérateur.")
        else:
            try:
                evidence = service.register_bytes(
                    intervention_id, upload.getvalue(), upload.name, description=description,
                    source_ref=source_ref, collected_at=collected_at, collected_by=collected_by,
                    registered_by=operator, tool=tool or None, expected_sha256=expected or None)
                st.success(f"Preuve {evidence.reference} enregistrée — SHA-256 {evidence.sha256}")
            except (ValueError, DatabaseError) as exc:
                st.error(f"Preuve refusée : {exc}")

with tab_register_md:
    text = service.custody_register_markdown(intervention_id)
    st.download_button("Télécharger le registre (Markdown)", text,
                       file_name=f"chaine-conservation-{intervention_id[:8]}.md", mime="text/markdown")
    st.markdown(text)
