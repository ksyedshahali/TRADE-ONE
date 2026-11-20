# broker_lite.py
import os
import socket
from kiteconnect import KiteConnect

# Monkey-patch Python's socket to force IPv4.
# This prevents Kite Connect from using dynamic/temporary IPv6 addresses,
# which causes "IP not allowed" errors on the Zerodha Developer Console.
old_getaddrinfo = socket.getaddrinfo
def new_getaddrinfo(*args, **kwargs):
    responses = old_getaddrinfo(*args, **kwargs)
    # Filter to only return IPv4 (AF_INET) addresses
    ipv4_responses = [r for r in responses if r[0] == socket.AF_INET]
    return ipv4_responses if ipv4_responses else responses

socket.getaddrinfo = new_getaddrinfo

def get_kite_instance(access_token=None):
    """Initializes and returns a KiteConnect instance."""
    api_key = os.getenv("KITE_API_KEY")
    if not api_key:
        raise ValueError("KITE_API_KEY not found in environment variables.")
        
    kite = KiteConnect(api_key=api_key)
    if access_token:
        kite.set_access_token(access_token)
    return kite
