"""Page Streamlit « Activity Monitor » (M2) : chronologie et traçabilité des événements.

Lecture seule vis-à-vis de PentAGI : la page n'envoie rien à PentAGI et ne
déclenche aucune action. Seule écriture possible : l'import, dans la base de
l'application, d'un fichier au contrat interne choisi par l'opérateur.
Toute la logique testable est dans services/activity_monitor.py.
"""
from __future__ import annotations

from datetime import date, datetime

import streamlit as st

from core.streamlit_db import require_database
from database.errors import InterventionNotFoundError
from database.repositories.intervention_repository import InterventionRepository
from integrations.file_import import EventImporter, ImportFileError
from models.event import Event
from services import activity_monitor as view
from services.event_service import EventService

st.set_page_config(page_title="Activity Monitor — PentAGI Monitor", page_icon="🛰️", layout="wide")
st.title("Activity Monitor")
st.caption("Chronologie et provenance des événements de l'intervention — lecture seule vis-à-vis de PentAGI")

database = require_database()
service = EventService(database)
interventions = InterventionRepository(database).get_all()
if not interventions:
    st.info("Aucune intervention enregistrée : créez d'abord une intervention.")
    st.stop()

# -- Filtres --------------------------------------------------------------------------
with st.sidebar:
    st.header("Filtres")
    by_id = {i.id: i for i in interventions}
    intervention_id = st.selectbox(
        "Intervention", options=list(by_id),
        format_func=lambda i: f"{by_id[i].title} — {by_id[i].target_ip} ({i[:8]})",
    )
    period = st.date_input("Période (dates UTC)", value=(), format="YYYY-MM-DD")
    start: date | None = period[0] if len(period) >= 1 else None
    end: date | None = period[1] if len(period) == 2 else start
    sources = st.multiselect("Source", Event.SOURCES, format_func=view.SOURCE_LABELS.get)
    types = st.multiselect("Type", Event.TYPES, format_func=view.TYPE_LABELS.get)
    statuses = st.multiselect("Statut", Event.STATUSES, format_func=view.STATUS_LABELS.get)
    origin = st.selectbox(
        "Provenance", options=["", "manual", "import"],
        format_func=lambda o: "Toutes" if not o else view.ORIGIN_LABELS[o],
    )
    text = st.text_input("Recherche (description, acteur)")
    newest_first = st.toggle("Plus récents d'abord", value=False)
    limit = st.number_input("Nombre maximum affiché", min_value=10, max_value=10_000, value=1000, step=100)

try:
    criteria = view.build_filter(
        intervention_id=intervention_id, start=start, end=end, sources=sources, types=types,
        statuses=statuses, origin=origin or None, text=text, limit=int(limit),
        newest_first=newest_first,
    )
except ValueError as exc:
    st.error(f"Filtres invalides : {exc}")
    st.stop()

events = service.search(criteria)
total = service.count(criteria)
batches = {b.id: b for b in service.batches.list(intervention_id)}

col1, col2, col3, col4 = st.columns(4)
col1.metric("Événements (filtres)", total)
col2.metric("Affichés", len(events))
col3.metric("Importés (affichés)", sum(e.origin == "import" for e in events))
col4.metric("Saisis manuellement (affichés)", sum(e.origin == "manual" for e in events))
if total > len(events):
    st.caption(f"Affichage limité à {len(events)} événements sur {total} : affinez les filtres.")

tab_timeline, tab_detail, tab_import = st.tabs(["Chronologie", "Détail d'un événement", "Imports"])

# -- Chronologie ------------------------------------------------------------------------
with tab_timeline:
    if not events:
        st.info("Aucun événement ne correspond aux filtres.")
    else:
        try:
            import plotly.express as px
        except ImportError:  # plotly facultatif
            px = None
        if px is not None:
            figure = px.scatter(
                x=[datetime.fromisoformat(e.ts_utc.replace("Z", "+00:00")) for e in events],
                y=[view.TYPE_LABELS[e.type] for e in events],
                color=[view.STATUS_LABELS[e.status] for e in events],
                hover_name=[e.description[:80] for e in events],
                labels={"x": "Horodatage (UTC)", "y": "Type", "color": "Statut"},
            )
            figure.update_traces(marker={"size": 11})
            st.plotly_chart(figure, use_container_width=True)
        st.dataframe(view.timeline_rows(events, batches), use_container_width=True, hide_index=True)

# -- Détail --------------------------------------------------------------------------------
with tab_detail:
    if not events:
        st.info("Aucun événement à détailler.")
    else:
        by_event = {e.id: e for e in events}
        selected = st.selectbox(
            "Événement", options=list(by_event),
            format_func=lambda i: f"{by_event[i].ts_utc} · {view.TYPE_LABELS[by_event[i].type]} · "
                                  f"{by_event[i].description[:60]}",
        )
        event = by_event[selected]
        provenance = service.provenance(event)
        st.markdown(f"**Provenance :** {provenance.label}")
        details = view.event_details(event, provenance)
        st.dataframe([{"Champ": k, "Valeur": str(v)} for k, v in details.items()],
                     use_container_width=True, hide_index=True)
        st.subheader("Enregistrement d'origine (raw)")
        raw = view.raw_for_display(provenance)
        if raw is None:
            st.caption("Aucune donnée d'origine conservée pour cet événement.")
        else:
            st.json(raw)

# -- Imports -------------------------------------------------------------------------------
with tab_import:
    st.markdown(
        "Import d'un fichier **au contrat interne** (JSON : tableau d'objets ; CSV : en-têtes "
        "du contrat). Aucun format natif PentAGI n'est supposé — voir "
        "`docs/M2-CONTRAT-EVENT.md`. Réimporter le même fichier n'ajoute aucun événement."
    )
    with st.form("import_form", clear_on_submit=False):
        upload = st.file_uploader("Fichier d'événements", type=["json", "csv"])
        imported_by = st.text_input("Importé par (opérateur)")
        submitted = st.form_submit_button("Importer dans l'intervention sélectionnée")
    if submitted:
        if upload is None or not imported_by.strip():
            st.error("Choisissez un fichier et indiquez l'opérateur.")
        else:
            try:
                report = EventImporter(database).import_bytes(
                    upload.getvalue(), file_name=upload.name,
                    intervention_id=intervention_id, imported_by=imported_by,
                )
            except (ImportFileError, InterventionNotFoundError, ValueError) as exc:
                st.error(f"Import impossible : {exc}")
            else:
                level, message = view.import_summary(report)
                getattr(st, level)(message)
                if report.batch.error_count or report.batch.status == "failed":
                    st.dataframe(view.errors_for_display(report.batch),
                                 use_container_width=True, hide_index=True)

    st.subheader("Historique des imports de l'intervention")
    history = service.batches.list(intervention_id)
    if not history:
        st.caption("Aucun import pour cette intervention.")
    else:
        st.dataframe(view.batch_rows(history), use_container_width=True, hide_index=True)
        by_batch = {b.id: b for b in history}
        chosen = st.selectbox(
            "Erreurs d'un lot", options=list(by_batch),
            format_func=lambda i: f"{by_batch[i].started_at} · {by_batch[i].file_name} · "
                                  f"{view.BATCH_STATUS_LABELS[by_batch[i].status]}",
        )
        errors = view.errors_for_display(by_batch[chosen])
        if errors:
            st.dataframe(errors, use_container_width=True, hide_index=True)
        else:
            st.caption("Aucune erreur pour ce lot.")
