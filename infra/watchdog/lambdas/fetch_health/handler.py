"""Watchdog tool Lambda: checks gateway deep health JSON and Lightsail instance metrics."""

from __future__ import annotations

import datetime as dt
import json
import os
import urllib.error
import urllib.request
from typing import Any

import boto3

_CACHED_HEALTH_TOKEN: str | None = None


def _get_health_check_token() -> str:
    global _CACHED_HEALTH_TOKEN
    if _CACHED_HEALTH_TOKEN is not None:
        return _CACHED_HEALTH_TOKEN
    param_name = os.getenv("HEALTH_CHECK_TOKEN_PARAM", "").strip()
    if param_name:
        ssm = boto3.client("ssm", region_name=os.getenv("AWS_REGION", "us-east-2"))
        resp = ssm.get_parameter(Name=param_name, WithDecryption=True)
        val = str((resp.get("Parameter") or {}).get("Value") or "")
        if val:
            _CACHED_HEALTH_TOKEN = val
        return val
    _CACHED_HEALTH_TOKEN = os.getenv("HEALTH_CHECK_TOKEN", "")
    return _CACHED_HEALTH_TOKEN


def _is_bedrock_agent_event(event: Any) -> bool:
    return isinstance(event, dict) and (
        "messageVersion" in event or ("actionGroup" in event and "apiPath" in event)
    )


def _extract_params(event: Any) -> dict[str, Any]:
    """Extract parameters cleanly from direct JSON or Bedrock Action Group events."""
    if not isinstance(event, dict):
        return {}
    params: dict[str, Any] = {}
    for item in event.get("parameters") or []:
        if isinstance(item, dict) and item.get("name"):
            params[str(item["name"])] = item.get("value")
    req_body = event.get("requestBody") or {}
    content = req_body.get("content") or {}
    app_json = content.get("application/json") or {}
    for prop in app_json.get("properties") or []:
        if isinstance(prop, dict) and prop.get("name"):
            params[str(prop["name"])] = prop.get("value")
    for k, v in event.items():
        if k not in {
            "messageVersion",
            "agent",
            "inputText",
            "sessionId",
            "actionGroup",
            "apiPath",
            "httpMethod",
            "parameters",
            "requestBody",
            "sessionAttributes",
            "promptSessionAttributes",
        }:
            params[k] = v
    return params


def _format_response(event: Any, payload: dict[str, Any], status_code: int = 200) -> dict[str, Any]:
    """Return Bedrock Action Group envelope when invoked by an Agent, else raw JSON dict."""
    if _is_bedrock_agent_event(event):
        return {
            "messageVersion": str(event.get("messageVersion", "1.0")),
            "response": {
                "actionGroup": str(event.get("actionGroup", "")),
                "apiPath": str(event.get("apiPath", "/fetch-health")),
                "httpMethod": str(event.get("httpMethod", "POST")),
                "httpStatusCode": status_code,
                "responseBody": {
                    "application/json": {
                        "body": json.dumps(payload),
                    }
                },
            },
        }
    return payload


def _build_health_url(domain_name: str, health_check_path: str) -> str:
    base = domain_name.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        base = f"https://{base}"
    path = health_check_path.strip()
    if not path.startswith("/"):
        path = f"/{path}"
    return f"{base}{path}"


def _parse_json_health_body(
    status_code: int, content_type: str, raw_body: str, url: str
) -> dict[str, Any]:
    ct_lower = content_type.lower()
    stripped = raw_body.lstrip()
    if "text/html" in ct_lower or stripped.startswith("<"):
        return {
            "url": url,
            "http_status": status_code,
            "content_type": content_type,
            "valid_json": False,
            "healthy": False,
            "gateway_status": None,
            "components": {},
            "timestamp_utc": None,
            "error": (
                "Received HTML instead of JSON health payload "
                "(likely SPA fallback; verify Caddy routing and HEALTH_CHECK_PATH)"
            ),
        }

    try:
        parsed = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        return {
            "url": url,
            "http_status": status_code,
            "content_type": content_type,
            "valid_json": False,
            "healthy": False,
            "gateway_status": None,
            "components": {},
            "timestamp_utc": None,
            "error": f"Invalid JSON in health response: {exc}",
        }

    if not isinstance(parsed, dict) or "status" not in parsed:
        return {
            "url": url,
            "http_status": status_code,
            "content_type": content_type,
            "valid_json": False,
            "healthy": False,
            "gateway_status": None,
            "components": {},
            "timestamp_utc": None,
            "error": "JSON health payload missing required 'status' field",
        }

    gateway_status = parsed.get("status")
    healthy = status_code == 200 and gateway_status == "healthy"
    return {
        "url": url,
        "http_status": status_code,
        "content_type": content_type,
        "valid_json": True,
        "healthy": healthy,
        "gateway_status": gateway_status,
        "components": parsed.get("components") or {},
        "timestamp_utc": parsed.get("timestamp_utc"),
        "error": None if healthy else f"HTTP {status_code}, status={gateway_status}",
    }


def check_http_health(
    domain_name: str,
    health_check_path: str,
    health_check_token: str,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Fetch deep health endpoint and require valid JSON with a 'status' field."""
    url = _build_health_url(domain_name, health_check_path)
    headers = {
        "Accept": "application/json",
        "User-Agent": "TradeOne-Watchdog/1.0",
    }
    if health_check_token:
        headers["X-Health-Token"] = health_check_token

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status_code = getattr(resp, "status", None) or resp.getcode()
            content_type = resp.headers.get("Content-Type", "")
            raw_body = resp.read().decode("utf-8", errors="replace")
        return _parse_json_health_body(status_code, content_type, raw_body, url)
    except urllib.error.HTTPError as exc:
        content_type = exc.headers.get("Content-Type", "") if exc.headers else ""
        try:
            raw_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            raw_body = ""
        if raw_body.strip():
            return _parse_json_health_body(exc.code, content_type, raw_body, url)
        return {
            "url": url,
            "http_status": exc.code,
            "content_type": content_type,
            "valid_json": False,
            "healthy": False,
            "gateway_status": None,
            "components": {},
            "timestamp_utc": None,
            "error": f"HTTP {exc.code}: {exc.reason}",
        }
    except Exception as exc:
        return {
            "url": url,
            "http_status": None,
            "content_type": None,
            "valid_json": False,
            "healthy": False,
            "gateway_status": None,
            "components": {},
            "timestamp_utc": None,
            "error": f"Health request failed: {exc}",
        }


def check_lightsail_health(
    instance_name: str,
    region: str,
    lookback_minutes: int = 15,
    lightsail_client: Any = None,
) -> dict[str, Any]:
    """Query Lightsail instance state and 15-minute CPU / StatusCheckFailed metrics."""
    client = lightsail_client or boto3.client("lightsail", region_name=region)
    now = dt.datetime.now(dt.timezone.utc)
    start_time = now - dt.timedelta(minutes=lookback_minutes)

    result: dict[str, Any] = {
        "instance_name": instance_name,
        "region": region,
        "state": None,
        "running": False,
        "public_ip": None,
        "metrics": {},
        "error": None,
    }
    try:
        resp = client.get_instance(instanceName=instance_name)
        inst = resp.get("instance") or {}
        state_name = ((inst.get("state") or {}).get("name") or "").lower()
        result["state"] = state_name or None
        result["running"] = state_name == "running"
        result["public_ip"] = inst.get("publicIpAddress")
    except Exception as exc:
        result["error"] = f"get_instance failed: {exc}"
        return result

    metric_specs = [
        ("CPUUtilization", "Percent"),
        ("StatusCheckFailed_Instance", "Count"),
        ("StatusCheckFailed_System", "Count"),
    ]
    for metric_name, unit in metric_specs:
        try:
            m_resp = client.get_instance_metric_data(
                instanceName=instance_name,
                metricName=metric_name,
                period=300,
                startTime=start_time,
                endTime=now,
                unit=unit,
                statistics=["Average", "Maximum"],
            )
            points = m_resp.get("metricData") or []
            if points:
                latest = sorted(points, key=lambda p: str(p.get("timestamp", "")))[-1]
                result["metrics"][metric_name] = {
                    "average": latest.get("average"),
                    "maximum": latest.get("maximum"),
                    "unit": latest.get("unit", unit),
                    "timestamp": str(latest.get("timestamp", "")),
                }
            else:
                result["metrics"][metric_name] = {"average": None, "maximum": None, "points": 0}
        except Exception as exc:
            result["metrics"][metric_name] = {"error": str(exc)}

    return result


def lambda_handler(event: dict[str, Any] | None, context: Any) -> dict[str, Any]:
    """Entry point for fetch_health Lambda."""
    params = _extract_params(event)
    domain_name = str(params.get("domain_name") or os.getenv("DOMAIN_NAME", "3-137-63-199.sslip.io"))
    health_path = str(params.get("health_check_path") or os.getenv("HEALTH_CHECK_PATH", "/api/health/deep"))
    health_token = _get_health_check_token()
    instance_name = str(
        params.get("lightsail_instance_name") or os.getenv("LIGHTSAIL_INSTANCE_NAME", "Ubuntu-1")
    )
    region = os.getenv("LIGHTSAIL_REGION") or os.getenv("AWS_REGION", "us-east-2")

    raw_lookback = params.get("lookback_minutes", os.getenv("HEALTH_LOOKBACK_MINUTES", "15"))
    try:
        lookback_minutes = max(5, min(60, int(raw_lookback)))
    except (TypeError, ValueError):
        lookback_minutes = 15

    http_result = check_http_health(domain_name, health_path, health_token, timeout=5.0)
    lightsail_result = check_lightsail_health(instance_name, region, lookback_minutes=lookback_minutes)

    payload = {
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "overall_healthy": bool(http_result["healthy"] and lightsail_result["running"]),
        "http_health": http_result,
        "lightsail": lightsail_result,
    }
    return _format_response(event, payload)
