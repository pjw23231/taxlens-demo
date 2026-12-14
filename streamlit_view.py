"""One isolated, in-memory original desk per Streamlit browser session."""
from pathlib import Path
from urllib.parse import urlsplit

import streamlit as st

from streamlit_desk import new_desk, release, valid


st.set_page_config(page_title="TaxLens · 홈택스 입력 작업대", page_icon=":material/document_scanner:",
                   layout="wide", initial_sidebar_state="collapsed")


@st.cache_resource(scope="session", show_spinner=False, on_release=release, validate=valid)
def desk_key():
    return new_desk()


st.html(Path(__file__).with_name("streamlit_style.css"))
scan = "&scan=1" if st.query_params.get("scan") == "1" else ""
# Community Cloud serves the outer shell at / and proxies this app at /~/+/.
# Only select a constant path here. Never direct a session to a supplied host.
host = urlsplit(st.context.url or "").hostname or ""
cloud = host.endswith(".streamlit.app") or any(
    ".streamlit.app" in st.context.headers.get(name, "")
    for name in ("Host", "Origin", "X-Forwarded-Host")
)
root = "/~/+/" if cloud else "/"
st.iframe(f"{root}desk/#session={desk_key()}{scan}", height="stretch", width="stretch",
          alt="TaxLens 홈택스 입력 작업대")
