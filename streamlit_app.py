"""Streamlit entry point for the original TaxLens desktop, including its API."""
from pathlib import Path

import streamlit as st
from starlette.routing import Route

from streamlit_desk import bridge, ready, lifespan


app = st.App(
    Path(__file__).with_name("streamlit_view.py"),
    lifespan=lifespan,
    routes=[
        Route("/desk-ready", ready),
        Route("/desk/{action:path}", bridge, methods=["GET", "POST"]),
    ],
)
