"""Watchdog tool Lambda: queries Prometheus metrics with clean fallback when unreachable."""

from __future__ import annotations

import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request
from typing import Any


PROMQL_QUERIES: dict[str, str] = {
    "up": "up",
    "http_5xx_rate_pct": (
        '100 * sum by (job) (rate(http_requests_total{status=~"5..|5xx"}[5m])) '
        "/ clamp_min(sum by (job) (rate(http_requests_total[5m])), 1e-9)"
    ),
    "p95_latency_seconds": (
        "histogram_quantile(0.95, sum by (le, job) (rate(http_request_duration_seconds_bucket[5m])))"
    ),
    "backtests_total": "sum by (strategy, market) (tradeone_backtests_total)",
    "market_cache_requests_total": "sum by (result, tier) (tradeone_market_cache_requests_total)",
}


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
                "apiPath": str(event.get("apiPath", "/fetch-metrics")),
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


def _query_prometheus_instant(
    base_url: str,
    promql: str,
    auth_header: str,
    timeout: float,
) -> list[dict[str, Any]]:
    query_str = urllib.parse.urlencode({"query": promql})
    endpoint = f"{base_url.rstrip('/')}/api/v1/query?{query_str}"
    headers = {
        "Accept": "application/json",
        "User-Agent": "TradeOne-Watchdog/1.0",
    }
    if auth_header:
        headers["Authorization"] = auth_header

    req = urllib.request.Request(endpoint, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", errors="replace")
    parsed = json.loads(body)
    if parsed.get("status") != "success":
        raise RuntimeError(f"Prometheus query failed: {parsed.get('error', 'unknown error')}")

    raw_results = (parsed.get("data") or {}).get("result") or []
    compact: list[dict[str, Any]] = []
    for item in raw_results[:30]:
        val = item.get("value") or []
        compact.append(
            {
                "metric": item.get("metric") or {},
                "value": val[1] if len(val) > 1 else None,
            }
        )
    return compact


def fetch_prometheus_metrics(
    prometheus_url: str,
    auth_header: str = "",
    total_budget_seconds: float = 2.8,
) -> dict[str, Any]:
    """Query configured Prometheus server; return clean unavailable payload if unset or down."""
    base_url = prometheus_url.strip()
    if not base_url:
        return {
            "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "available": False,
            "reason": "PROMETHEUS_URL is not configured (private Prometheus on 127.0.0.1:9090)",
            "metrics": {},
        }

    deadline = time.monotonic() + total_budget_seconds
    metrics: dict[str, Any] = {}
    errors: dict[str, str] = {}

    for name, promql in PROMQL_QUERIES.items():
        remaining = deadline - time.monotonic()
        if remaining <= 0.15:
            errors[name] = "Skipped: 3s Prometheus query budget exceeded"
            break
        per_req_timeout = min(2.5, remaining)
        try:
            metrics[name] = _query_prometheus_instant(base_url, promql, auth_header, per_req_timeout)
        except Exception as exc:
            err_msg = str(exc)
            errors[name] = err_msg
            # Fail fast if the first query cannot connect or times out so Lambda returns <= 3s.
            if not metrics:
                return {
                    "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "available": False,
                    "reason": f"Prometheus unreachable at {base_url}: {err_msg}",
                    "metrics": {},
                }

    return {
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "available": bool(metrics),
        "reason": None if metrics else "; ".join(f"{k}: {v}" for k, v in errors.items()),
        "metrics": metrics,
        "partial_errors": errors or None,
    }


def lambda_handler(event: dict[str, Any] | None, context: Any) -> dict[str, Any]:
    """Entry point for fetch_metrics Lambda."""
    params = _extract_params(event)
    prometheus_url = str(params.get("prometheus_url") or os.getenv("PROMETHEUS_URL", ""))
    auth_header = os.getenv("PROMETHEUS_AUTH_HEADER", "")
    payload = fetch_prometheus_metrics(prometheus_url, auth_header=auth_header)
    return _format_response(event, payload)
