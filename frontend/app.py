import streamlit as st
import api_client
from admin_ui import render_admin_dashboard
from ai_analyst_ui import render_ai_analyst_dock
from auth_ui import render_auth_ui
from dashboard_ui import render_user_dashboard
from session_cookie import (
    clear_auth_cookie,
    is_admin_role,
    logout_user,
    normalize_role,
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

# 2. Restore session once on initial page load/refresh (never after explicit logout in same tab)
if not st.session_state.token and not st.session_state.get("_cookie_checked", False):
    restored = restore_session_from_cookie(api_client)
    if not restored and st.session_state.pop("_pending_cookie_clear", False):
        clear_auth_cookie()

# 3. Render login or authenticated dashboard
if not st.session_state.token:
    render_auth_ui()
else:
    # Flush newly minted JWT into browser cookie on the first rendered dashboard frame
    pending_token = st.session_state.pop("_pending_cookie_set", None)
    if pending_token:
        write_auth_cookie(pending_token)

    if st.session_state.get("_profile_token") != st.session_state.token:
        try:
            me_res = api_client.get("/api/users/me", token=st.session_state.token)
            if me_res.status_code == 200:
                me_data = me_res.json()
                st.session_state.username = (
                    me_data.get("Username")
                    or me_data.get("username")
                    or st.session_state.username
                )
                st.session_state.role = normalize_role(
                    me_data.get("Role")
                    or me_data.get("role")
                    or st.session_state.role
                )
                st.session_state.first_name = me_data.get("FirstName") or ""
                st.session_state.last_name = me_data.get("LastName") or ""
                st.session_state.email = me_data.get("Email") or ""
                st.session_state.kite_connected = me_data.get("KiteConnected", False)
                st.session_state._profile_token = st.session_state.token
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

    if is_admin_role(st.session_state.get("role")):
        render_admin_dashboard()
    else:
        render_user_dashboard()
        render_ai_analyst_dock(st.session_state.token)
