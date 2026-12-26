"""Point d'entrée Streamlit — page « Overview ».

Application d'observation et d'audit en LECTURE SEULE vis-à-vis de PentAGI :
elle n'exécute aucun test d'intrusion, ne déclenche aucune action sur la cible
et ne modifie aucune autorisation de PentAGI.

Le schéma est géré par les migrations numérotées. L'application crée une base
neuve si besoin, mais ne migre JAMAIS automatiquement une base existante : la
montée de version passe par « python -m database.migrate apply --confirm ».
"""
from __future__ import annotations

import streamlit as st

from core.streamlit_db import require_database
from database.errors import DatabaseError
from services.intervention_service import STATUS_LABELS, InterventionService
from services.overview import build_overview


def main() -> None:
    st.set_page_config(page_title="PentAGI Monitor", page_icon="🛡️", layout="wide")
    st.title("PentAGI Monitor — Overview")
    st.caption("Supervision et audit de l'expérimentation PentAGI — lecture seule vis-à-vis de PentAGI")

    database = require_database()
    interventions = InterventionService(database)

    with st.sidebar.expander("Nouvelle intervention", expanded=not interventions.repository.get_all()):
        if interventions.scope:
            st.caption("Périmètre autorisé : " + ", ".join(interventions.scope))
        else:
            st.caption("Aucun périmètre configuré (PENTAGI_MONITOR_ALLOWED_TARGETS).")
        with st.form("create"):
            title = st.text_input("Titre")
            target = st.text_input("IP cible", value="10.10.10.20")
            operator = st.text_input("Opérateur (superviseur)")
            agent = st.text_input("Agent", value="PentAGI")
            llm = st.text_input("LLM", value="Gemini")
            if st.form_submit_button("Créer"):
                try:
                    created = interventions.create(title=title, target_ip=target, operator=operator,
                                                   agent=agent, llm=llm)
                    st.success(f"Intervention créée ({created.id[:8]}).")
                except (ValueError, DatabaseError) as exc:
                    st.error(str(exc))

    existing = interventions.repository.get_all()
    if not existing:
        st.info("Aucune intervention : créez-en une dans la barre latérale.")
        st.stop()
    by_id = {i.id: i for i in existing}
    intervention_id = st.selectbox(
        "Intervention", options=list(by_id),
        format_func=lambda i: f"{by_id[i].title} — {by_id[i].target_ip} "
                              f"({STATUS_LABELS[by_id[i].status]}, {i[:8]})")
    stats = build_overview(database, intervention_id)
    current = stats.intervention

    st.markdown(f"**Cible :** `{current.target_ip}` · **Agent :** {current.agent} · **LLM :** {current.llm} · "
                f"**Statut :** {STATUS_LABELS[current.status]} · **Début :** {current.started_at or '—'} · "
                f"**Fin :** {current.ended_at or '—'}")
    actions = {"planned": [("Démarrer", "running"), ("Interrompre", "aborted")],
               "running": [("Terminer", "completed"), ("Interrompre", "aborted")]}.get(current.status, [])
    for column, (label, target_status) in zip(st.columns(max(len(actions), 1)), actions):
        if column.button(label):
            try:
                interventions.change_status(intervention_id, target_status)
                st.rerun()
            except (ValueError, DatabaseError) as exc:
                st.error(str(exc))

    for alert in stats.alerts:
        st.warning(alert)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Événements", stats.events_total, f"{stats.events_imported} importés", delta_color="off")
    c2.metric("Points d'approbation", stats.approvals.approval_points,
              f"{stats.approvals.refused} refusé(s)", delta_color="off")
    c3.metric("Preuves", stats.evidences_total, f"{stats.evidences_verified} vérifiée(s)", delta_color="off")
    c4.metric("Imports", stats.imports_total, f"{stats.imports_with_problems} avec problème", delta_color="off")
    st.caption("Pages : Activity Monitor (événements), Evidence Management (preuves), "
               "Approval Tracking (décisions et journal des actions).")


if __name__ == "__main__":
    main()
