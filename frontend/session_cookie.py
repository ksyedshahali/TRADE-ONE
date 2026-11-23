import base64
import json
from urllib.parse import unquote

import streamlit as st
import streamlit.components.v1 as components

COOKIE_NAME = "tradeone_token"
COOKIE_MAX_AGE_SECONDS = 3600  # Matches 60-minute JWT expiry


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
        window.parent.document.cookie = "{COOKIE_NAME}=; path=/; max-age=0; SameSite=Lax";
        </script>
        """,
        height=0,
    )


def restore_session_from_cookie(api_client) -> bool:
    """Restores and verifies a user session from the browser cookie after page refresh."""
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
    st.session_state.role = (
        me_data.get("Role")
        or me_data.get("role")
        or claims.get("role")
        or "user"
    )
    st.session_state.first_name = me_data.get("FirstName") or ""
    st.session_state.last_name = me_data.get("LastName") or ""
    st.session_state.email = me_data.get("Email") or ""
    st.session_state.kite_connected = me_data.get("KiteConnected", False)
    return True


def logout_user() -> None:
    """Wipes all per-user session state (strategies, results, AI jobs) and clears the auth cookie."""
    st.session_state.clear()
    st.session_state["_pending_cookie_clear"] = True
    st.rerun()
