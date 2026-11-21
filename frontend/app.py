import streamlit as st
import api_client
from admin_ui import render_admin_dashboard
from ai_analyst_ui import render_ai_analyst_dock
from auth_ui import render_auth_ui
from dashboard_ui import render_user_dashboard

st.set_page_config(layout="wide", page_title="Trade One")

if "token" not in st.session_state:
    st.session_state.token = None
    st.session_state.role = None
    st.session_state.username = None

if not st.session_state.token:
    render_auth_ui()
else:
    if "first_name" not in st.session_state:
        try:
            me_res = api_client.get("/api/users/me", token=st.session_state.token)
            if me_res.status_code == 200:
                me_data = me_res.json()
                st.session_state.first_name = me_data.get("FirstName") or ""
                st.session_state.last_name = me_data.get("LastName") or ""
                st.session_state.email = me_data.get("Email") or ""
                st.session_state.kite_connected = me_data.get("KiteConnected", False)
            elif me_res.status_code == 401:
                st.session_state.clear()
                st.rerun()
        except Exception:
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
    else:
        render_user_dashboard()
        render_ai_analyst_dock(st.session_state.token)
