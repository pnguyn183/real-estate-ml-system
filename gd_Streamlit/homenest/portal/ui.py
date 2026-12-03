"""Small UI boundary injected by app.py, reusing HomeNest cards/media/navigation."""
from dataclasses import dataclass
from typing import Callable

import streamlit as st


@dataclass
class PortalUI:
    heading: Callable
    navigate: Callable
    open_detail: Callable
    render_grid: Callable
    render_card: Callable
    request_delete: Callable
    image_path: Callable
    property_photo: Callable
    toggle_favorite: Callable


def flash(message):
    st.session_state.flash = message
    st.rerun()
