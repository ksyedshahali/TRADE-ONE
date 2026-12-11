import socket
from typing import Optional
from urllib.parse import parse_qs, urlparse

from kiteconnect import KiteConnect

from shared.config import get_settings
from shared.models import User
from shared.security import decrypt_secret

# Isolated exclusively inside broker_service:
# Force IPv4 so Zerodha Kite Connect does not reject dynamic IPv6 addresses.
_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_only_getaddrinfo(*args, **kwargs):
    responses = _orig_getaddrinfo(*args, **kwargs)
    ipv4 = [r for r in responses if r[0] == socket.AF_INET]
    return ipv4 if ipv4 else responses


socket.getaddrinfo = _ipv4_only_getaddrinfo


def extract_request_token(raw_token: str) -> str:
    """Extract a Zerodha request_token from either a raw token or callback redirect URL."""
    req_token = raw_token.strip()
    if "request_token=" in req_token:
        qs = parse_qs(urlparse(req_token).query)
        if "request_token" in qs:
            req_token = qs["request_token"][0]
    return req_token


def resolve_user_kite_credentials(user: Optional[User]) -> tuple[str, str, bool]:
    """Return (api_key, api_secret, using_global_fallback) for a user, preferring per-user Fernet creds."""
    settings = get_settings()
    user_key = ""
    user_secret = ""
    if user is not None:
        user_key = (decrypt_secret(user.KiteApiKeyEncrypted) or "").strip()
        user_secret = (decrypt_secret(user.KiteApiSecretEncrypted) or "").strip()

    if user_key:
        api_secret = user_secret or (settings.KITE_API_SECRET or "").strip()
        return user_key, api_secret, False

    env_key = (settings.KITE_API_KEY or "").strip()
    env_secret = user_secret or (settings.KITE_API_SECRET or "").strip()
    return env_key, env_secret, bool(env_key)


def get_kite_instance(access_token: Optional[str] = None, api_key: Optional[str] = None) -> KiteConnect:
    settings = get_settings()
    resolved_key = (api_key or "").strip() or (settings.KITE_API_KEY or "").strip()
    if not resolved_key:
        raise ValueError("Kite API key is not configured for this user or environment.")
    kite = KiteConnect(api_key=resolved_key)
    if access_token:
        kite.set_access_token(access_token)
    return kite
