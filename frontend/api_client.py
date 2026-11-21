import os
import requests
from dotenv import load_dotenv

load_dotenv(override=False)

GATEWAY_URL = os.getenv("GATEWAY_URL", "http://127.0.0.1:8000").rstrip("/")


def auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def get(path: str, token: str = None, params: dict = None, timeout: int = 30):
    headers = auth_headers(token) if token else {}
    return requests.get(f"{GATEWAY_URL}{path}", headers=headers, params=params, timeout=timeout)


def post(path: str, token: str = None, json: dict = None, data: dict = None, timeout: int = 60):
    headers = auth_headers(token) if token else {}
    return requests.post(f"{GATEWAY_URL}{path}", headers=headers, json=json, data=data, timeout=timeout)


def delete(path: str, token: str = None, timeout: int = 30):
    headers = auth_headers(token) if token else {}
    return requests.delete(f"{GATEWAY_URL}{path}", headers=headers, timeout=timeout)
