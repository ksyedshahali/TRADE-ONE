import streamlit as st
import api_client
from admin_ui import render_admin_dashboard
from ai_analyst_ui import render_ai_analyst_dock
from auth_ui import render_auth_ui
from dashboard_ui import render_user_dashboard
from session_cookie import (
    clear_auth_cookie,
    logout_user,
    restore_session_from_cookie,
    write_auth_cookie,
)

st.set_page_config(layout="wide", page_title="Trade One")

if "token" not in st.session_state:
    st.session_state.token = None
    st.session_state.role = None
    st.session_state.username = None

# 1. Handle pending cookie clear (after explicit Logout or expired 401 token)
just_cleared = st.session_state.pop("_pending_cookie_clear", False)
if just_cleared:
    clear_auth_cookie()

# 2. Restore session on browser refresh (F5) if no token in memory
if not st.session_state.token and not just_cleared:
    restore_session_from_cookie(api_client)

# 3. Render login or authenticated dashboard
if not st.session_state.token:
    render_auth_ui()
else:
    # Flush newly minted JWT into browser cookie on the first rendered dashboard frame
    pending_token = st.session_state.pop("_pending_cookie_set", None)
    if pending_token:
        write_auth_cookie(pending_token)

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
                logout_user()
        except Exception:
            pass

    st.title(f"Dashboard: {(st.session_state.username or 'USER').upper()} 🟢")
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
