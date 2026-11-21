import socket
from typing import Optional
from kiteconnect import KiteConnect
from shared.config import get_settings

# Isolated exclusively inside broker_service:
# Force IPv4 so Zerodha Kite Connect does not reject dynamic IPv6 addresses.
_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_only_getaddrinfo(*args, **kwargs):
    responses = _orig_getaddrinfo(*args, **kwargs)
    ipv4 = [r for r in responses if r[0] == socket.AF_INET]
    return ipv4 if ipv4 else responses


socket.getaddrinfo = _ipv4_only_getaddrinfo


def get_kite_instance(access_token: Optional[str] = None) -> KiteConnect:
    settings = get_settings()
    if not settings.KITE_API_KEY:
        raise ValueError("KITE_API_KEY is not configured in environment variables.")
    kite = KiteConnect(api_key=settings.KITE_API_KEY)
    if access_token:
        kite.set_access_token(access_token)
    return kite
