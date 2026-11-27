import base64
import json
from urllib.parse import unquote

import streamlit as st
import streamlit.components.v1 as components

COOKIE_NAME = "tradeone_token"
COOKIE_MAX_AGE_SECONDS = 3600  # Matches 60-minute JWT expiry


def normalize_role(role: str | None) -> str:
    """Normalize role claims for consistent case-insensitive comparisons."""
    return str(role or "user").strip().lower()


def is_admin_role(role: str | None) -> bool:
    """Return True only when the normalized role is 'admin'."""
    return normalize_role(role) == "admin"


def _decode_jwt_claims(token: str) -> dict:
    """Decodes JWT payload claims ONLY after the backend verifies the token."""
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        return json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except Exception:
        return {}


def read_auth_cookie() -> str | None:
    try:
        raw = st.context.cookies.get(COOKIE_NAME)
        return unquote(raw) if raw else None
    except Exception:
        return None


def write_auth_cookie(token: str) -> None:
    token_json = json.dumps(token)
    components.html(
        f"""
        <script>
        (function() {{
            const val = encodeURIComponent({token_json});
            window.parent.document.cookie = "{COOKIE_NAME}=" + val + "; path=/; max-age={COOKIE_MAX_AGE_SECONDS}; SameSite=Lax";
        }})();
        </script>
        """,
        height=0,
    )


def clear_auth_cookie() -> None:
    components.html(
        f"""
        <script>
        (function() {{
            const expired = "path=/; max-age=0; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax";
            window.parent.document.cookie = "{COOKIE_NAME}=; " + expired;
        }})();
        </script>
        """,
        height=0,
    )


def begin_authenticated_session(access_token: str, username: str, role: str | None) -> None:
    """Clear any previous user's session state and initialize a fresh authenticated session."""
    st.session_state.clear()
    st.query_params.clear()
    st.session_state.token = access_token
    st.session_state.username = username
    st.session_state.role = normalize_role(role)
    # Prevent stale st.context.cookies from overwriting this newly logged-in session
    st.session_state["_cookie_checked"] = True
    st.session_state["_pending_cookie_set"] = access_token


def restore_session_from_cookie(api_client) -> bool:
    """Restores and verifies a user session from the browser cookie once per tab load."""
    st.session_state["_cookie_checked"] = True
    token = read_auth_cookie()
    if not token:
        return False

    try:
        me_res = api_client.get("/api/users/me", token=token)
    except Exception:
        return False

    if me_res.status_code != 200:
        st.session_state["_pending_cookie_clear"] = True
        return False

    me_data = me_res.json()
    claims = _decode_jwt_claims(token)

    st.session_state.token = token
    st.session_state.username = (
        me_data.get("Username")
        or me_data.get("username")
        or claims.get("sub")
        or "USER"
    )
    st.session_state.role = normalize_role(
        me_data.get("Role")
        or me_data.get("role")
        or claims.get("role")
        or "user"
    )
    st.session_state.first_name = me_data.get("FirstName") or ""
    st.session_state.last_name = me_data.get("LastName") or ""
    st.session_state.email = me_data.get("Email") or ""
    st.session_state.kite_connected = me_data.get("KiteConnected", False)
    st.session_state["_profile_token"] = token
    return True


def logout_user() -> None:
    """Wipes all per-user session state, query params, and prevents stale cookie re-login."""
    st.session_state.clear()
    st.query_params.clear()
    # Keep _cookie_checked=True so st.context.cookies (frozen to initial WS request)
    # cannot resurrect the logged-out user on subsequent reruns in the same tab.
    st.session_state["_cookie_checked"] = True
    st.session_state["_pending_cookie_clear"] = True
    st.rerun()
