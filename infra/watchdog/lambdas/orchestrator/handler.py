"""Watchdog orchestrator Lambda: synthetic health check, SSM deduplication, AI triage, and alerts."""

from __future__ import annotations

import datetime as dt
import json
import os
import urllib.error
import urllib.request
import uuid
from typing import Any

import boto3
from botocore.exceptions import ClientError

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


MAX_TOOL_TURNS = 5
DEFAULT_REMINDER_HOURS = 4.0

SYSTEM_PROMPT = (
    "You are an expert SRE investigating a production outage for Trade One v5 "
    "(Docker Compose on AWS Lightsail Ubuntu-1 with Caddy, FastAPI microservices, "
    "Postgres, and Redis).\n"
    "Always inspect evidence using your tools (fetch_health, fetch_metrics, fetch_logs) "
    "before drawing conclusions.\n"
    "Return a concise, actionable incident report with EXACTLY these 4 markdown sections:\n"
    "**Root Cause:** <1-2 sentences citing the failing component/error>\n"
    "**Evidence:** <bullet points with concrete timestamps, statuses, metrics, or redacted log lines>\n"
    "**Exact SSH Fix:** <concrete Linux/Docker commands for /opt/tradeone on Ubuntu-1>\n"
    "**Prevention:** <1-2 concrete engineering or operational safeguards>"
)

CONVERSE_TOOLS: list[dict[str, Any]] = [
    {
        "toolSpec": {
            "name": "fetch_health",
            "description": (
                "Check live https gateway /api/health/deep component statuses and "
                "AWS Lightsail instance CPU and StatusCheckFailed metrics."
            ),
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "lookback_minutes": {
                            "type": "integer",
                            "description": "Lightsail metric lookback window in minutes (default 15).",
                        }
                    },
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "fetch_metrics",
            "description": (
                "Query Prometheus metrics (up, 5xx rate, p95 latency, backtests, cache hit rate). "
                "Returns available=false cleanly if PROMETHEUS_URL is unset or unreachable."
            ),
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {},
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "fetch_logs",
            "description": (
                "Fetch up to 45 recent redacted ERROR/Exception/Traceback/CRITICAL lines "
                "across the 7 /tradeone/v5/* CloudWatch log groups."
            ),
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "lookback_minutes": {
                            "type": "integer",
                            "description": "CloudWatch Logs lookback window in minutes (default 15).",
                        }
                    },
                }
            },
        }
    },
]


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _parse_iso(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed
    except ValueError:
        return None


def _build_health_url(domain_name: str, health_check_path: str) -> str:
    base = domain_name.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        base = f"https://{base}"
    path = health_check_path.strip()
    if not path.startswith("/"):
        path = f"/{path}"
    return f"{base}{path}"


def run_synthetic_check(
    domain_name: str,
    health_check_path: str,
    health_check_token: str,
    instance_name: str,
    lightsail_client: Any = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Perform fast (<1s typical) gateway JSON + Lightsail running check without invoking an LLM."""
    url = _build_health_url(domain_name, health_check_path)
    headers = {"Accept": "application/json", "User-Agent": "TradeOne-Watchdog/1.0"}
    if health_check_token:
        headers["X-Health-Token"] = health_check_token

    http_ok = False
    http_status: int | None = None
    gateway_status: Any = None
    http_error: str | None = None
    components: dict[str, Any] = {}

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            http_status = getattr(resp, "status", None) or resp.getcode()
            content_type = resp.headers.get("Content-Type", "")
            raw_body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        http_status = exc.code
        content_type = exc.headers.get("Content-Type", "") if exc.headers else ""
        try:
            raw_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            raw_body = ""
    except Exception as exc:
        content_type = ""
        raw_body = ""
        http_error = f"HTTP request failed: {exc}"

    if http_error is None:
        ct_lower = content_type.lower()
        stripped = raw_body.lstrip()
        if "text/html" in ct_lower or stripped.startswith("<"):
            http_error = "Received HTML response instead of JSON health payload"
        else:
            try:
                parsed = json.loads(raw_body) if raw_body else None
                if not isinstance(parsed, dict) or "status" not in parsed:
                    http_error = "JSON response missing required 'status' field"
                else:
                    gateway_status = parsed.get("status")
                    components = parsed.get("components") or {}
                    http_ok = http_status == 200 and gateway_status == "healthy"
                    if not http_ok:
                        http_error = f"HTTP {http_status}, gateway status={gateway_status}"
            except json.JSONDecodeError as exc:
                http_error = f"Invalid JSON response: {exc}"

    ls_state: str | None = None
    ls_ok = False
    ls_error: str | None = None
    try:
        ls = lightsail_client or boto3.client("lightsail", region_name=os.getenv("AWS_REGION", "us-east-2"))
        inst_resp = ls.get_instance(instanceName=instance_name)
        ls_state = ((inst_resp.get("instance") or {}).get("state") or {}).get("name")
        ls_ok = (ls_state or "").lower() == "running"
        if not ls_ok:
            ls_error = f"Lightsail state is '{ls_state}'"
    except Exception as exc:
        ls_error = f"Lightsail check failed: {exc}"

    return {
        "healthy": bool(http_ok and ls_ok),
        "url": url,
        "http_ok": http_ok,
        "http_status": http_status,
        "gateway_status": gateway_status,
        "http_error": http_error,
        "components": components,
        "lightsail_instance": instance_name,
        "lightsail_state": ls_state,
        "lightsail_ok": ls_ok,
        "lightsail_error": ls_error,
    }


def read_ssm_state(ssm_client: Any, param_name: str, now_iso: str) -> dict[str, Any]:
    """Read deduplication state from SSM Parameter Store, defaulting to UP on first run."""
    try:
        resp = ssm_client.get_parameter(Name=param_name)
        raw = (resp.get("Parameter") or {}).get("Value") or "{}"
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and parsed.get("status") in {"UP", "DOWN"}:
            return parsed
    except ClientError as exc:
        code = (exc.response.get("Error") or {}).get("Code", "")
        if code != "ParameterNotFound":
            raise
    except json.JSONDecodeError:
        pass
    return {"status": "UP", "last_change_utc": now_iso, "last_alert_utc": None}


def write_ssm_state(ssm_client: Any, param_name: str, state: dict[str, Any]) -> None:
    """Persist deduplication state JSON back to SSM Parameter Store."""
    ssm_client.put_parameter(
        Name=param_name,
        Value=json.dumps(state),
        Type="String",
        Overwrite=True,
    )


def _invoke_tool_lambda(
    lambda_client: Any,
    tool_name: str,
    tool_input: dict[str, Any],
    function_map: dict[str, str],
) -> dict[str, Any]:
    fn_name = function_map.get(tool_name)
    if not fn_name:
        return {"error": f"Unknown tool: {tool_name}"}
    try:
        resp = lambda_client.invoke(
            FunctionName=fn_name,
            InvocationType="RequestResponse",
            Payload=json.dumps(tool_input or {}).encode("utf-8"),
        )
        raw = resp["Payload"].read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw else {}
    except Exception as exc:
        return {"error": f"Tool {tool_name} invocation failed: {exc}"}


def _extract_converse_text(message: dict[str, Any]) -> str:
    parts = [
        block["text"]
        for block in (message.get("content") or [])
        if isinstance(block, dict) and isinstance(block.get("text"), str)
    ]
    return "\n".join(parts).strip()


def run_converse_triage(
    initial_check: dict[str, Any],
    bedrock_runtime: Any,
    lambda_client: Any,
    model_id: str,
    function_map: dict[str, str],
) -> str:
    """Run Bedrock Converse tool-use loop (up to MAX_TOOL_TURNS) and return 4-part analysis."""
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": [
                {
                    "text": (
                        "Production health check FAILED. Investigate using your tools "
                        "(fetch_health, fetch_metrics, fetch_logs) and produce the 4-part "
                        "incident report.\n\nInitial synthetic probe:\n"
                        + json.dumps(initial_check, default=str)
                    )
                }
            ],
        }
    ]

    for turn in range(MAX_TOOL_TURNS + 1):
        kwargs: dict[str, Any] = {
            "modelId": model_id,
            "messages": messages,
            "system": [{"text": SYSTEM_PROMPT}],
            "inferenceConfig": {"maxTokens": 1200, "temperature": 0.1},
        }
        # Allow tool calls for up to MAX_TOOL_TURNS; on the final wrap-up turn omit toolConfig
        # so the model synthesizes the collected evidence into the 4-part alert.
        if turn < MAX_TOOL_TURNS:
            kwargs["toolConfig"] = {"tools": CONVERSE_TOOLS}

        response = bedrock_runtime.converse(**kwargs)
        assistant_msg = (response.get("output") or {}).get("message") or {}
        stop_reason = response.get("stopReason", "")
        messages.append(assistant_msg)

        tool_uses = [
            block["toolUse"]
            for block in (assistant_msg.get("content") or [])
            if isinstance(block, dict) and "toolUse" in block
        ]
        if stop_reason != "tool_use" or not tool_uses or turn >= MAX_TOOL_TURNS:
            text = _extract_converse_text(assistant_msg)
            if text:
                return text
            break

        tool_results: list[dict[str, Any]] = []
        for tu in tool_uses:
            tool_name = str(tu.get("name", ""))
            tool_input = tu.get("input") or {}
            tool_output = _invoke_tool_lambda(lambda_client, tool_name, tool_input, function_map)
            tool_results.append(
                {
                    "toolResult": {
                        "toolUseId": str(tu.get("toolUseId", "")),
                        "content": [{"json": tool_output}],
                        "status": "error" if "error" in tool_output else "success",
                    }
                }
            )
        messages.append({"role": "user", "content": tool_results})

    return _build_fallback_triage(initial_check, reason="Model produced no final summary text.")


def _invoke_bedrock_agent(
    initial_check: dict[str, Any],
    agent_runtime: Any,
    agent_id: str,
    agent_alias_id: str,
) -> str:
    prompt = (
        "Production health check FAILED. Call fetch_health, fetch_metrics, and fetch_logs "
        "and return Root Cause, Evidence, Exact SSH Fix, and Prevention.\n\n"
        + json.dumps(initial_check, default=str)
    )
    resp = agent_runtime.invoke_agent(
        agentId=agent_id,
        agentAliasId=agent_alias_id,
        sessionId=f"watchdog-{uuid.uuid4().hex[:12]}",
        inputText=prompt,
    )
    chunks: list[str] = []
    for event in resp.get("completion") or []:
        chunk = event.get("chunk")
        if chunk and "bytes" in chunk:
            data = chunk["bytes"]
            chunks.append(data.decode("utf-8", errors="replace") if isinstance(data, bytes) else str(data))
    text = "".join(chunks).strip()
    if not text:
        raise RuntimeError("Bedrock Agent returned empty completion")
    return text


def _build_fallback_triage(initial_check: dict[str, Any], reason: str) -> str:
    return (
        f"**Root Cause:** Gateway/Lightsail health check failed ({initial_check.get('http_error') or initial_check.get('lightsail_error') or 'unhealthy'}).\n"
        f"**Evidence:**\n"
        f"- URL: `{initial_check.get('url')}` -> HTTP `{initial_check.get('http_status')}`, "
        f"gateway_status=`{initial_check.get('gateway_status')}`\n"
        f"- Lightsail `{initial_check.get('lightsail_instance')}` state: `{initial_check.get('lightsail_state')}`\n"
        f"- AI triage fallback reason: {reason}\n"
        "**Exact SSH Fix:** `ssh ubuntu@3.137.63.199 \"cd /opt/tradeone && docker compose -f docker-compose.prod.yml ps && docker compose -f docker-compose.prod.yml logs --tail=50\"`\n"
        "**Prevention:** Review CloudWatch `/tradeone/v5/*` logs and ensure all containers pass Docker healthchecks."
    )


def run_triage(
    initial_check: dict[str, Any],
    lambda_client: Any,
    bedrock_runtime: Any,
    agent_runtime: Any | None,
    function_map: dict[str, str],
) -> tuple[str, str]:
    """Try Bedrock Agent if configured, else use Bedrock Converse; never fail silently."""
    agent_id = os.getenv("BEDROCK_AGENT_ID", "").strip()
    agent_alias_id = os.getenv("BEDROCK_AGENT_ALIAS_ID", "").strip()
    model_id = os.getenv("BEDROCK_MODEL_ID", "qwen.qwen3-32b-v1:0")

    if agent_id and agent_alias_id:
        try:
            rt = agent_runtime or boto3.client(
                "bedrock-agent-runtime", region_name=os.getenv("AWS_REGION", "us-east-2")
            )
            analysis = _invoke_bedrock_agent(initial_check, rt, agent_id, agent_alias_id)
            return analysis, "bedrock-agent"
        except Exception as exc:
            # Automatically fall back to Converse on any ValidationException / ClientError.
            fallback_note = f"Agent failed ({exc}); fell back to Converse"
    else:
        fallback_note = None

    try:
        analysis = run_converse_triage(
            initial_check=initial_check,
            bedrock_runtime=bedrock_runtime,
            lambda_client=lambda_client,
            model_id=model_id,
            function_map=function_map,
        )
        return analysis, "bedrock-converse-fallback" if fallback_note else "bedrock-converse"
    except Exception as exc:
        return _build_fallback_triage(initial_check, reason=str(exc)), "deterministic-fallback"


def send_alerts(
    subject: str,
    body: str,
    discord_webhook_url: str,
    sns_topic_arn: str,
    sns_client: Any = None,
) -> dict[str, Any]:
    """Deliver alert message to Discord webhook and/or SNS topic."""
    delivery: dict[str, Any] = {"discord": "skipped", "sns": "skipped"}

    if discord_webhook_url:
        content = f"**{subject}**\n{body}"
        if len(content) > 1950:
            content = f"{content[:1947]}..."
        payload = json.dumps({"content": content}).encode("utf-8")
        req = urllib.request.Request(
            discord_webhook_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "TradeOne-Watchdog/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                delivery["discord"] = f"sent (HTTP {getattr(resp, 'status', 204)})"
        except Exception as exc:
            delivery["discord"] = f"error: {exc}"

    if sns_topic_arn:
        try:
            sns = sns_client or boto3.client("sns", region_name=os.getenv("AWS_REGION", "us-east-2"))
            sns.publish(
                TopicArn=sns_topic_arn,
                Subject=subject[:100],
                Message=body,
            )
            delivery["sns"] = "sent"
        except Exception as exc:
            delivery["sns"] = f"error: {exc}"

    return delivery


def lambda_handler(
    event: dict[str, Any] | None,
    context: Any,
    *,
    ssm_client: Any = None,
    lightsail_client: Any = None,
    lambda_client: Any = None,
    bedrock_runtime: Any = None,
    agent_runtime: Any = None,
    sns_client: Any = None,
) -> dict[str, Any]:
    """Scheduled every 5 minutes by EventBridge Scheduler."""
    region = os.getenv("AWS_REGION", "us-east-2")
    domain_name = os.getenv("DOMAIN_NAME", "3-137-63-199.sslip.io")
    health_path = os.getenv("HEALTH_CHECK_PATH", "/api/health/deep")
    health_token = _get_health_check_token()
    instance_name = os.getenv("LIGHTSAIL_INSTANCE_NAME", "Ubuntu-1")
    ssm_param = os.getenv("SSM_STATE_PARAM", "/tradeone/v5/watchdog/state")
    discord_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    sns_arn = os.getenv("SNS_TOPIC_ARN", "").strip()

    try:
        reminder_hours = max(0.5, float(os.getenv("ALERT_REMINDER_HOURS", str(DEFAULT_REMINDER_HOURS))))
    except ValueError:
        reminder_hours = DEFAULT_REMINDER_HOURS

    ssm = ssm_client or boto3.client("ssm", region_name=region)
    ls = lightsail_client or boto3.client("lightsail", region_name=region)

    now = _utcnow()
    now_iso = now.isoformat()

    check = run_synthetic_check(
        domain_name=domain_name,
        health_check_path=health_path,
        health_check_token=health_token,
        instance_name=instance_name,
        lightsail_client=ls,
    )
    prev_state = read_ssm_state(ssm, ssm_param, now_iso)
    prev_status = prev_state.get("status", "UP")

    if check["healthy"]:
        if prev_status == "UP":
            return {
                "action": "noop",
                "status": "UP",
                "healthy": True,
                "checked_at_utc": now_iso,
            }

        # DOWN -> UP recovery transition: single RESOLVED notification.
        down_since = _parse_iso(prev_state.get("last_change_utc"))
        downtime_str = (
            f" after ~{int((now - down_since).total_seconds() // 60)}m downtime"
            if down_since
            else ""
        )
        new_state = {
            "status": "UP",
            "last_change_utc": now_iso,
            "last_alert_utc": prev_state.get("last_alert_utc"),
        }
        write_ssm_state(ssm, ssm_param, new_state)

        subject = f"[RESOLVED] Trade One Watchdog: {domain_name} recovered"
        body = (
            f"Trade One production health check is **UP** again{downtime_str}.\n"
            f"- Checked: `{check['url']}` -> HTTP {check['http_status']} (`healthy`)\n"
            f"- Lightsail `{instance_name}`: `{check['lightsail_state']}`\n"
            f"- Recovered at: `{now_iso}`"
        )
        delivery = send_alerts(subject, body, discord_url, sns_arn, sns_client=sns_client)
        return {
            "action": "resolved",
            "status": "UP",
            "healthy": True,
            "checked_at_utc": now_iso,
            "delivery": delivery,
        }

    # Unhealthy path
    if prev_status == "DOWN":
        last_alert = _parse_iso(prev_state.get("last_alert_utc"))
        if last_alert and (now - last_alert) < dt.timedelta(hours=reminder_hours):
            return {
                "action": "suppressed",
                "status": "DOWN",
                "healthy": False,
                "checked_at_utc": now_iso,
                "last_alert_utc": prev_state.get("last_alert_utc"),
            }
        is_reminder = True
        last_change_utc = prev_state.get("last_change_utc") or now_iso
    else:
        is_reminder = False
        last_change_utc = now_iso

    lmb = lambda_client or boto3.client("lambda", region_name=region)
    brt = bedrock_runtime or boto3.client("bedrock-runtime", region_name=region)
    function_map = {
        "fetch_health": os.getenv("FETCH_HEALTH_FUNCTION_NAME", "tradeone-watchdog-fetch-health"),
        "fetch_metrics": os.getenv("FETCH_METRICS_FUNCTION_NAME", "tradeone-watchdog-fetch-metrics"),
        "fetch_logs": os.getenv("FETCH_LOGS_FUNCTION_NAME", "tradeone-watchdog-fetch-logs"),
    }

    analysis, triage_mode = run_triage(
        initial_check=check,
        lambda_client=lmb,
        bedrock_runtime=brt,
        agent_runtime=agent_runtime,
        function_map=function_map,
    )

    new_state = {
        "status": "DOWN",
        "last_change_utc": last_change_utc,
        "last_alert_utc": now_iso,
    }
    write_ssm_state(ssm, ssm_param, new_state)

    prefix = "REMINDER (Still DOWN)" if is_reminder else "INCIDENT"
    subject = f"[{prefix}] Trade One Watchdog: {domain_name} unhealthy"
    body = f"Timestamp: `{now_iso}` | Triage: `{triage_mode}`\n\n{analysis}"
    delivery = send_alerts(subject, body, discord_url, sns_arn, sns_client=sns_client)

    return {
        "action": "reminder" if is_reminder else "incident_alert",
        "status": "DOWN",
        "healthy": False,
        "triage_mode": triage_mode,
        "checked_at_utc": now_iso,
        "delivery": delivery,
    }
