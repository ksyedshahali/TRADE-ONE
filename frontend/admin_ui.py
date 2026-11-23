import pandas as pd
import streamlit as st
import api_client
from session_cookie import logout_user


def render_admin_dashboard():
    token = st.session_state.token

    if st.button("Logout"):
        logout_user()

    st.subheader("Admin Console: Registered Users")
    res = api_client.get("/api/users", token=token)
    if res.status_code == 200:
        st.dataframe(pd.DataFrame(res.json()), use_container_width=True, hide_index=True)
    else:
        st.error(res.json().get("detail", "Failed to load users."))

    st.subheader("Manage Users (Cascades Strategies & Trade Logs)")
    with st.form("delete_user_form"):
        user_id_to_del = st.number_input("User ID to Delete", min_value=1, step=1)
        if st.form_submit_button("Delete User"):
            del_res = api_client.delete(f"/api/users/{user_id_to_del}", token=token)
            if del_res.status_code == 200:
                st.success(f"User {user_id_to_del} deleted.")
                st.rerun()
            else:
                st.error(del_res.json().get("detail", "Error deleting user."))
