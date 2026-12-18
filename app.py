"""Entry point of the web app: gives each visitor their own workspace, then builds the page.

A visitor's workspace id is kept in the address (`?ws=...`), so a refresh or a bookmark
returns to the same folder. A new visitor gets a fresh copy of the example.
"""
import os
import runpy

import streamlit as st

from core import workspace

st.set_page_config(page_title="TimeTable Studio", page_icon="📅", layout="wide",
                   initial_sidebar_state="expanded")

ws_id = st.query_params.get("ws")
if not workspace.valid_id(ws_id):
    ws_id = st.session_state.get("ws_id") or workspace.new_id()
    st.query_params["ws"] = ws_id
st.session_state.ws_id = ws_id
folder = workspace.ensure(ws_id)

with workspace.inside(folder):
    runpy.run_path(os.path.join(workspace.ROOT, "wizard.py"), run_name="__main__")
