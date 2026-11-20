# app_lite.py
import streamlit as st
import requests

from auth_ui import render_auth_ui
from admin_ui import render_admin_dashboard
from dashboard_ui import render_user_dashboard

API_URL = "http://127.0.0.1:8000"
st.set_page_config(layout="wide", page_title="Trade One Auth")

if "token" not in st.session_state:
    st.session_state.token = None
    st.session_state.role = None
    st.session_state.username = None

if not st.session_state.token:
    render_auth_ui()
else:
    if "first_name" not in st.session_state:
        headers = {"Authorization": f"Bearer {st.session_state.token}"}
        try:
            me_res = requests.get(f"{API_URL}/users/me", headers=headers)
            if me_res.status_code == 200:
                me_data = me_res.json()
                st.session_state.first_name = me_data.get("FirstName") or ""
                st.session_state.last_name = me_data.get("LastName") or ""
                st.session_state.email = me_data.get("Email") or ""
                st.session_state.kite_connected = me_data.get("KiteConnected", False)
            else:
                st.session_state.first_name = ""
                st.session_state.last_name = ""
                st.session_state.email = ""
                st.session_state.kite_connected = False
        except:
            pass

    st.title(f"Dashboard: {st.session_state.username.upper()} 🟢")
    fname = st.session_state.get("first_name", "")
    lname = st.session_state.get("last_name", "")
    email = st.session_state.get("email", "")
    if fname or lname:
        st.markdown(f"**👤 Profile:** {fname} {lname} &nbsp; | &nbsp; **✉️ Email:** {email}")
        st.divider()
    
    if st.session_state.role == "admin":
        render_admin_dashboard()
    elif st.session_state.role == "user":
        render_user_dashboard()