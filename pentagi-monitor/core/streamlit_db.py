"""Accès base partagé par les pages Streamlit (initialisé une fois par processus).

Une base existante n'est JAMAIS migrée depuis l'interface : la montée de
version passe par « python -m database.migrate apply --confirm ».
"""
from __future__ import annotations

import streamlit as st

from core.config import get_settings
from database.connection import Database
from database.errors import MigrationError, MigrationRequiredError


@st.cache_resource(show_spinner=False)
def get_database() -> Database:
    database = Database(get_settings())
    database.initialize(allow_upgrade=False)
    return database


def require_database() -> Database:
    """Base prête et vérifiée, sinon message explicite et arrêt de la page."""
    try:
        return get_database()
    except MigrationRequiredError as exc:
        st.warning(f"Migration du schéma requise. {exc}")
        st.stop()
    except MigrationError as exc:
        st.error(f"Schéma de base incohérent : affichage interrompu. {exc}")
        st.stop()
    raise AssertionError("inaccessible")  # pragma: no cover - st.stop() lève
