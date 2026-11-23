import streamlit as st
import api_client


def render_auth_ui():
    st.title("Trade One 🔒")
    st.write("Microservices Architecture: Streamlit UI ➔ API Gateway ➔ Auth / Market / Engine / Broker / Ledger")

    if "auth_mode" not in st.session_state:
        st.session_state.auth_mode = "Login"
    if "reg_success" not in st.session_state:
        st.session_state.reg_success = False

    current_index = 0 if st.session_state.auth_mode == "Login" else 1
    mode = st.radio(
        "Authentication",
        ["Login", "Register"],
        index=current_index,
        horizontal=True,
        label_visibility="collapsed",
    )
    st.session_state.auth_mode = mode

    if mode == "Login":
        if st.session_state.reg_success:
            st.success("Registered successfully! Please log in.")
            st.session_state.reg_success = False

        with st.form("login_form"):
            user = st.text_input("Username")
            pwd = st.text_input("Password", type="password")
            if st.form_submit_button("Login"):
                try:
                    res = api_client.post("/api/auth/token", data={"username": user, "password": pwd})
                    if res.status_code == 200:
                        data = res.json()
                        st.session_state.token = data["access_token"]
                        st.session_state.role = data["role"]
                        st.session_state.username = user
                        st.session_state["_pending_cookie_set"] = data["access_token"]
                        st.rerun()
                    else:
                        st.error(res.json().get("detail", "Invalid credentials."))
                except Exception as exc:
                    st.error(f"API Gateway unreachable: {exc}")

    elif mode == "Register":
        with st.form("register_form"):
            new_fname = st.text_input("First Name")
            new_lname = st.text_input("Last Name")
            new_dob = st.date_input("Date of Birth")
            new_email = st.text_input("Email")
            new_user = st.text_input("Username")
            new_pwd = st.text_input("Password", type="password")
            confirm_pwd = st.text_input("Confirm Password", type="password")

            if st.form_submit_button("Register"):
                if new_pwd != confirm_pwd:
                    st.error("Passwords do not match!")
                elif not (new_fname and new_lname and new_email and new_user and new_pwd):
                    st.error("Please fill in all fields.")
                else:
                    payload = {
                        "first_name": new_fname,
                        "last_name": new_lname,
                        "dob": str(new_dob),
                        "email": new_email,
                        "username": new_user,
                        "password": new_pwd,
                    }
                    try:
                        res = api_client.post("/api/auth/register", json=payload)
                        if res.status_code in (200, 201):
                            st.session_state.reg_success = True
                            st.session_state.auth_mode = "Login"
                            st.rerun()
                        else:
                            st.error(res.json().get("detail", "Registration failed."))
                    except Exception as exc:
                        st.error(f"API Gateway unreachable: {exc}")
