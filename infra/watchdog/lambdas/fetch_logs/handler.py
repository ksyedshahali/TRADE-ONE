"""Watchdog tool Lambda: queries recent CloudWatch error logs with strict secret redaction."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from typing import Any

import boto3

_CACHED_HEALTH_TOKEN: str | None = None


def _get_health_check_token() -> str:
    global _CACHED_HEALTH_TOKEN
    if _CACHED_HEALTH_TOKEN is not None:
        return _CACHED_HEALTH_TOKEN
    param_name = os.getenv("HEALTH_CHECK_TOKEN_PARAM", "").strip()
    if param_name:
        try:
            ssm = boto3.client("ssm", region_name=os.getenv("AWS_REGION", "us-east-2"))
            resp = ssm.get_parameter(Name=param_name, WithDecryption=True)
            val = str((resp.get("Parameter") or {}).get("Value") or "")
            if val:
                _CACHED_HEALTH_TOKEN = val
            return val
        except Exception:
            return ""
    _CACHED_HEALTH_TOKEN = os.getenv("HEALTH_CHECK_TOKEN", "")
    return _CACHED_HEALTH_TOKEN


DEFAULT_LOG_GROUPS = [
    "/tradeone/v5/gateway",
    "/tradeone/v5/auth",
    "/tradeone/v5/market-data",
    "/tradeone/v5/engine",
    "/tradeone/v5/broker",
    "/tradeone/v5/ledger",
    "/tradeone/v5/ai-assistant",
]

_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}(?:\.[A-Za-z0-9_-]{4,})?\b")
_BEARER_RE = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9\-._~+/]+=*")
_AWS_KEY_RE = re.compile(r"\b(?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}\b")
_URL_CREDS_RE = re.compile(r"(://[^:\s/@\"']*:)[^@\s/\"']+@")
_SECRET_KV_RE = re.compile(
    r"""(?i)(["']?(?:x-health-token|aws_secret_access_key|secret_access_key|[a-z0-9_]*(?:api_?key|api_?secret|access_?token|refresh_?token|request_?token|health_?check_?token|secret_?key|jwt_?secret|password|passwd|pwd|private_?key|webhook_?url))["']?\s*[:=]\s*["']?)([^\s"',}\]]+)"""
)


def _is_bedrock_agent_event(event: Any) -> bool:
    return isinstance(event, dict) and (
        "messageVersion" in event or ("actionGroup" in event and "apiPath" in event)
    )


def _extract_params(event: Any) -> dict[str, Any]:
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
    if _is_bedrock_agent_event(event):
        return {
            "messageVersion": str(event.get("messageVersion", "1.0")),
            "response": {
                "actionGroup": str(event.get("actionGroup", "")),
                "apiPath": str(event.get("apiPath", "/fetch-logs")),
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


def redact_secrets(text: str, extra_secrets: list[str] | None = None) -> str:
    """Scrub JWTs, Bearer tokens, AWS keys, connection passwords, API keys, and configured tokens."""
    redacted = text
    for secret in extra_secrets or []:
        if secret and len(secret) >= 4:
            redacted = redacted.replace(secret, "[REDACTED_TOKEN]")
    redacted = _JWT_RE.sub("[REDACTED_JWT]", redacted)
    redacted = _BEARER_RE.sub(r"\1[REDACTED_TOKEN]", redacted)
    redacted = _AWS_KEY_RE.sub("[REDACTED_AWS_KEY]", redacted)
    redacted = _URL_CREDS_RE.sub(r"\1[REDACTED]@", redacted)
    redacted = _SECRET_KV_RE.sub(r"\1[REDACTED]", redacted)
    return redacted


def fetch_recent_error_logs(
    log_groups: list[str],
    lookback_minutes: int = 15,
    max_lines: int = 45,
    filter_pattern: str = "?ERROR ?Exception ?Traceback ?CRITICAL",
    extra_secrets: list[str] | None = None,
    logs_client: Any = None,
) -> dict[str, Any]:
    """Query CloudWatch Logs filter_log_events across all app log groups and redact secrets."""
    region = os.getenv("AWS_REGION", "us-east-2")
    client = logs_client or boto3.client("logs", region_name=region)

    now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
    start_ms = now_ms - (lookback_minutes * 60 * 1000)

    collected: list[tuple[int, str, str]] = []
    group_errors: dict[str, str] = {}

    for group in log_groups:
        service_label = group.rstrip("/").split("/")[-1]
        try:
            resp = client.filter_log_events(
                logGroupName=group,
                startTime=start_ms,
                endTime=now_ms,
                filterPattern=filter_pattern,
                limit=max_lines,
            )
            for evt in resp.get("events") or []:
                ts_ms = int(evt.get("timestamp") or 0)
                msg = str(evt.get("message") or "").replace("\r", " ").strip()
                msg = redact_secrets(msg, extra_secrets=extra_secrets)
                if len(msg) > 500:
                    msg = f"{msg[:497]}..."
                if msg:
                    collected.append((ts_ms, service_label, msg))
        except Exception as exc:
            err_name = type(exc).__name__
            if "ResourceNotFoundException" in err_name or "ResourceNotFoundException" in str(exc):
                group_errors[group] = "Log group has not received streams yet"
            else:
                group_errors[group] = str(exc)

    # Keep newest up to max_lines, presented in chronological order for readable tracebacks.
    collected.sort(key=lambda item: item[0])
    total_found = len(collected)
    selected = collected[-max_lines:] if total_found > max_lines else collected

    formatted_lines = []
    for ts_ms, svc, msg in selected:
        ts_iso = dt.datetime.fromtimestamp(ts_ms / 1000.0, tz=dt.timezone.utc).strftime("%H:%M:%SZ")
        formatted_lines.append(f"[{ts_iso} {svc}] {msg}")

    return {
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "lookback_minutes": lookback_minutes,
        "filter_pattern": filter_pattern,
        "groups_queried": len(log_groups),
        "total_events_found": total_found,
        "returned_lines": len(formatted_lines),
        "truncated": total_found > max_lines,
        "lines": formatted_lines,
        "group_errors": group_errors or None,
    }


def lambda_handler(event: dict[str, Any] | None, context: Any) -> dict[str, Any]:
    """Entry point for fetch_logs Lambda."""
    params = _extract_params(event)
    raw_groups = params.get("log_groups") or os.getenv("LOG_GROUPS", "")
    if isinstance(raw_groups, list):
        log_groups = [str(g).strip() for g in raw_groups if str(g).strip()]
    elif isinstance(raw_groups, str) and raw_groups.strip():
        log_groups = [g.strip() for g in raw_groups.split(",") if g.strip()]
    else:
        log_groups = list(DEFAULT_LOG_GROUPS)

    raw_lookback = params.get("lookback_minutes", os.getenv("LOG_LOOKBACK_MINUTES", "15"))
    try:
        lookback_minutes = max(1, min(60, int(raw_lookback)))
    except (TypeError, ValueError):
        lookback_minutes = 15

    raw_max_lines = params.get("max_lines", os.getenv("LOG_MAX_LINES", "45"))
    try:
        max_lines = max(1, min(45, int(raw_max_lines)))
    except (TypeError, ValueError):
        max_lines = 45

    filter_pattern = str(
        params.get("filter_pattern")
        or os.getenv("LOG_FILTER_PATTERN", "?ERROR ?Exception ?Traceback ?CRITICAL")
    )

    extra_secrets = [s for s in [_get_health_check_token(), os.getenv("PROMETHEUS_AUTH_HEADER", "")] if s]
    payload = fetch_recent_error_logs(
        log_groups=log_groups,
        lookback_minutes=lookback_minutes,
        max_lines=max_lines,
        filter_pattern=filter_pattern,
        extra_secrets=extra_secrets,
    )
    return _format_response(event, payload)
