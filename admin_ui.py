import streamlit as st
import requests
import pandas as pd
#streamlit run app_lite.py
#uvicorn main:app --reload --port 8000

API_URL = "http://127.0.0.1:8000"

def render_admin_dashboard():
    if st.button("Logout"):
        st.session_state.token = None
        st.rerun()
        
    st.subheader("Admin Console: Registered Users")
    headers = {"Authorization": f"Bearer {st.session_state.token}"}
    res = requests.get(f"{API_URL}/users", headers=headers)
    
    if res.status_code == 200:
        st.dataframe(pd.DataFrame(res.json()), width="stretch")
        
    st.subheader("Manage Users")
    with st.form("delete_user_form"):
        user_id_to_del = st.number_input("User ID to Delete", min_value=1, step=1)
        if st.form_submit_button("Delete User"):
            del_res = requests.delete(f"{API_URL}/users/{user_id_to_del}", headers=headers)
            if del_res.status_code == 200:
                st.success(f"User {user_id_to_del} deleted.")
                st.rerun()
            else:
                st.error(del_res.json().get("detail", "Error deleting user."))



#now lets polish our database, idk you tell me do we need stored procedures, trigers and sharding and caching in db or not. 