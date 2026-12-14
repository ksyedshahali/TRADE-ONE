"""Unit tests for Stage 3/4 Monitor Ops AWS Watchdog Lambdas."""

from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError


ROOT = Path(__file__).resolve().parents[1]
LAMBDAS_DIR = ROOT / "infra" / "watchdog" / "lambdas"


def _load_handler(subdir: str, mod_name: str):
    path = LAMBDAS_DIR / subdir / "handler.py"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fetch_health_mod = _load_handler("fetch_health", "watchdog_fetch_health")
fetch_metrics_mod = _load_handler("fetch_metrics", "watchdog_fetch_metrics")
fetch_logs_mod = _load_handler("fetch_logs", "watchdog_fetch_logs")
orchestrator_mod = _load_handler("orchestrator", "watchdog_orchestrator")


class _FakeHTTPResponse:
    def __init__(self, body: str, status: int = 200, content_type: str = "application/json") -> None:
        self._body = body.encode("utf-8")
        self.status = status
        self.headers = {"Content-Type": content_type}

    def getcode(self) -> int:
        return self.status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


def _make_fake_lightsail(state: str = "running") -> MagicMock:
    client = MagicMock()
    client.get_instance.return_value = {
        "instance": {
            "state": {"name": state},
            "publicIpAddress": "3.137.63.199",
        }
    }
    client.get_instance_metric_data.return_value = {
        "metricData": [
            {
                "average": 12.5,
                "maximum": 24.0,
                "unit": "Percent",
                "timestamp": "2026-12-14T20:00:00+00:00",
            }
        ]
    }
    return client


# ---------------------------------------------------------------------------
# 1. Secret redaction & log truncation in fetch_logs
# ---------------------------------------------------------------------------
def test_fetch_logs_redacts_all_secret_patterns_and_caps_lines(monkeypatch):
    fake_logs = MagicMock()
    now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)

    def _filter_side_effect(**kwargs):
        if kwargs["logGroupName"] == "/tradeone/v5/gateway":
            return {
                "events": [
                    {
                        "timestamp": now_ms - 5000,
                        "message": (
                            "ERROR auth failed Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sigXYZ123 "
                            "X-Health-Token=supersecret_health_tok AKIAIOSFODNN7EXAMPLE"
                        ),
                    },
                    {
                        "timestamp": now_ms - 4000,
                        "message": (
                            "CRITICAL db=postgresql+asyncpg://tradeuser:SuperPass99!@postgres:5432/db "
                            'redis://:RedisPass77@redis:6379/0 KITE_API_SECRET="kite_sec_12345" password=hunter2'
                        ),
                    },
                ]
            }
        return {"events": []}

    fake_logs.filter_log_events.side_effect = _filter_side_effect
    monkeypatch.setenv("HEALTH_CHECK_TOKEN", "supersecret_health_tok")

    res = fetch_logs_mod.fetch_recent_error_logs(
        log_groups=["/tradeone/v5/gateway", "/tradeone/v5/engine"],
        lookback_minutes=15,
        max_lines=45,
        extra_secrets=["supersecret_health_tok"],
        logs_client=fake_logs,
    )

    joined = "\n".join(res["lines"])
    assert "eyJhbGciOi" not in joined
    assert "sigXYZ123" not in joined
    assert "supersecret_health_tok" not in joined
    assert "AKIAIOSFODNN7EXAMPLE" not in joined
    assert "SuperPass99!" not in joined
    assert "RedisPass77" not in joined
    assert "kite_sec_12345" not in joined
    assert "hunter2" not in joined
    assert "[REDACTED" in joined

    # Also test hard cap of 45 lines across many events
    fake_logs_many = MagicMock()
    fake_logs_many.filter_log_events.return_value = {
        "events": [{"timestamp": now_ms - i * 100, "message": f"ERROR burst #{i}"} for i in range(60)]
    }
    res_capped = fetch_logs_mod.fetch_recent_error_logs(
        log_groups=["/tradeone/v5/gateway"],
        max_lines=45,
        logs_client=fake_logs_many,
    )
    assert res_capped["total_events_found"] == 60
    assert res_capped["returned_lines"] == 45
    assert res_capped["truncated"] is True


# ---------------------------------------------------------------------------
# 2. HTML-200 rejection and strict JSON validation in fetch_health & orchestrator
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "status,content_type,body,expected_healthy,expected_valid_json",
    [
        (200, "text/html; charset=utf-8", "<!doctype html><html><body>Trade One</body></html>", False, False),
        (200, "application/json", '{"ok": true}', False, False),
        (200, "application/json", "not-json", False, False),
        (503, "application/json", '{"status": "degraded", "components": {"postgres": {"ok": false}}}', False, True),
        (200, "application/json", '{"status": "healthy", "components": {"postgres": {"ok": true}}}', True, True),
    ],
)
def test_health_json_validation_and_html_200_rejection(
    monkeypatch, status, content_type, body, expected_healthy, expected_valid_json
):
    fake_resp = _FakeHTTPResponse(body=body, status=status, content_type=content_type)
    monkeypatch.setattr(fetch_health_mod.urllib.request, "urlopen", lambda req, timeout=5.0: fake_resp)
    monkeypatch.setattr(orchestrator_mod.urllib.request, "urlopen", lambda req, timeout=5.0: fake_resp)

    http_res = fetch_health_mod.check_http_health(
        "3-137-63-199.sslip.io", "/api/health/deep", "tok-123"
    )
    assert http_res["healthy"] is expected_healthy
    assert http_res["valid_json"] is expected_valid_json

    fake_ls = _make_fake_lightsail("running")
    synth = orchestrator_mod.run_synthetic_check(
        "3-137-63-199.sslip.io", "/api/health/deep", "tok-123", "Ubuntu-1", lightsail_client=fake_ls
    )
    assert synth["healthy"] is expected_healthy


# ---------------------------------------------------------------------------
# 3. Graceful skip / fast unavailable payload in fetch_metrics
# ---------------------------------------------------------------------------
def test_fetch_metrics_skips_when_prometheus_url_unset(monkeypatch):
    def _fail_if_called(*args, **kwargs):
        raise AssertionError("urlopen must not be called when PROMETHEUS_URL is empty")

    monkeypatch.setattr(fetch_metrics_mod.urllib.request, "urlopen", _fail_if_called)
    monkeypatch.delenv("PROMETHEUS_URL", raising=False)

    res = fetch_metrics_mod.lambda_handler({}, None)
    assert res["available"] is False
    assert "not configured" in res["reason"].lower()
    assert res["metrics"] == {}


def test_fetch_metrics_handles_unreachable_prometheus(monkeypatch):
    monkeypatch.setattr(
        fetch_metrics_mod.urllib.request,
        "urlopen",
        lambda req, timeout=3.0: (_ for _ in ()).throw(OSError("Connection refused")),
    )
    res = fetch_metrics_mod.fetch_prometheus_metrics("http://127.0.0.1:9090")
    assert res["available"] is False
    assert "unreachable" in res["reason"].lower()


def test_fetch_metrics_parses_prometheus_success(monkeypatch):
    prom_json = json.dumps(
        {
            "status": "success",
            "data": {"result": [{"metric": {"job": "gateway"}, "value": [1700000000, "1"]}]},
        }
    )
    monkeypatch.setattr(
        fetch_metrics_mod.urllib.request,
        "urlopen",
        lambda req, timeout=3.0: _FakeHTTPResponse(prom_json, status=200),
    )
    res = fetch_metrics_mod.fetch_prometheus_metrics("http://prom.internal:9090", auth_header="Bearer abc")
    assert res["available"] is True
    assert res["metrics"]["up"][0]["metric"] == {"job": "gateway"}
    assert res["metrics"]["up"][0]["value"] == "1"


# ---------------------------------------------------------------------------
# 4. Bedrock Action Group envelope vs direct invocation across all 3 tool Lambdas
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("tool_mod,api_path", [
    (fetch_health_mod, "/fetch-health"),
    (fetch_metrics_mod, "/fetch-metrics"),
    (fetch_logs_mod, "/fetch-logs"),
])
def test_all_three_tool_lambdas_support_direct_and_bedrock_action_group(monkeypatch, tool_mod, api_path):
    monkeypatch.setattr(
        fetch_health_mod.urllib.request,
        "urlopen",
        lambda req, timeout=5.0: _FakeHTTPResponse('{"status": "healthy"}', status=200),
    )
    def _fake_boto_client(service_name, *args, **kwargs):
        if service_name == "lightsail":
            return _make_fake_lightsail("running")
        if service_name == "logs":
            return MagicMock(filter_log_events=MagicMock(return_value={"events": []}))
        return MagicMock()

    monkeypatch.setattr(fetch_health_mod.boto3, "client", _fake_boto_client)
    monkeypatch.delenv("PROMETHEUS_URL", raising=False)

    direct = tool_mod.lambda_handler({"lookback_minutes": 10}, None)
    assert isinstance(direct, dict)
    assert "messageVersion" not in direct
    assert "checked_at_utc" in direct

    ag_event = {
        "messageVersion": "1.0",
        "actionGroup": "watchdog_tools",
        "apiPath": api_path,
        "httpMethod": "POST",
        "requestBody": {
            "content": {
                "application/json": {
                    "properties": [{"name": "lookback_minutes", "type": "integer", "value": "10"}]
                }
            }
        },
    }
    ag_resp = tool_mod.lambda_handler(ag_event, None)
    assert ag_resp["messageVersion"] == "1.0"
    assert ag_resp["response"]["httpStatusCode"] == 200
    assert ag_resp["response"]["apiPath"] == api_path
    inner = json.loads(ag_resp["response"]["responseBody"]["application/json"]["body"])
    assert "checked_at_utc" in inner


# ---------------------------------------------------------------------------
# 5. Orchestrator SSM deduplication + Converse tool loop + Agent fallback
# ---------------------------------------------------------------------------
def _ssm_get_returns(state_dict: dict[str, Any]):
    ssm = MagicMock()
    ssm.get_parameter.return_value = {"Parameter": {"Value": json.dumps(state_dict)}}
    return ssm


def test_orchestrator_up_to_up_is_noop_and_zero_cost(monkeypatch):
    monkeypatch.setattr(
        orchestrator_mod.urllib.request,
        "urlopen",
        lambda req, timeout=5.0: _FakeHTTPResponse('{"status": "healthy", "components": {}}', status=200),
    )
    ssm = _ssm_get_returns({"status": "UP", "last_change_utc": "2026-12-14T19:00:00+00:00", "last_alert_utc": None})
    ls = _make_fake_lightsail("running")
    bedrock = MagicMock()
    lmb = MagicMock()
    sns = MagicMock()

    out = orchestrator_mod.lambda_handler(
        {}, None, ssm_client=ssm, lightsail_client=ls, lambda_client=lmb, bedrock_runtime=bedrock, sns_client=sns
    )
    assert out["action"] == "noop"
    ssm.put_parameter.assert_not_called()
    bedrock.converse.assert_not_called()
    lmb.invoke.assert_not_called()
    sns.publish.assert_not_called()


def test_orchestrator_up_to_down_runs_converse_tool_loop_and_sends_alerts(monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/123/abc")
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:us-east-2:123456789012:tradeone-watchdog-alerts")
    monkeypatch.delenv("BEDROCK_AGENT_ID", raising=False)

    posted_discord: list[tuple[str, str]] = []

    def _fake_urlopen(req, timeout=5.0):
        if "discord.com" in req.full_url:
            posted_discord.append((req.headers.get("User-agent", ""), req.data.decode("utf-8")))
            return _FakeHTTPResponse("", status=204, content_type="text/plain")
        return _FakeHTTPResponse('{"status": "degraded", "components": {"engine": {"ok": false}}}', status=503)

    monkeypatch.setattr(orchestrator_mod.urllib.request, "urlopen", _fake_urlopen)

    ssm = _ssm_get_returns({"status": "UP", "last_change_utc": "2026-12-14T18:00:00+00:00", "last_alert_utc": None})
    ls = _make_fake_lightsail("running")
    sns = MagicMock()

    lmb = MagicMock()
    lmb.invoke.return_value = {"Payload": io.BytesIO(json.dumps({"lines": ["[20:00Z engine] ERROR OOM"]}).encode())}

    bedrock = MagicMock()
    bedrock.converse.side_effect = [
        {
            "stopReason": "tool_use",
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {"toolUse": {"toolUseId": "tu-1", "name": "fetch_logs", "input": {"lookback_minutes": 15}}}
                    ],
                }
            },
        },
        {
            "stopReason": "end_turn",
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "text": (
                                "**Root Cause:** engine-service crashed due to OOM.\n"
                                "**Evidence:** `[20:00Z engine] ERROR OOM`\n"
                                "**Exact SSH Fix:** `docker compose -f docker-compose.prod.yml restart engine-service`\n"
                                "**Prevention:** Set memory limits."
                            )
                        }
                    ],
                }
            },
        },
    ]

    out = orchestrator_mod.lambda_handler(
        {}, None, ssm_client=ssm, lightsail_client=ls, lambda_client=lmb, bedrock_runtime=bedrock, sns_client=sns
    )
    assert out["action"] == "incident_alert"
    assert out["triage_mode"] == "bedrock-converse"
    lmb.invoke.assert_called_once()
    assert bedrock.converse.call_count == 2
    ssm.put_parameter.assert_called_once()
    written_state = json.loads(ssm.put_parameter.call_args.kwargs["Value"])
    assert written_state["status"] == "DOWN"
    assert len(posted_discord) == 1
    assert posted_discord[0][0] == "TradeOne-Watchdog/1.0"
    assert "Root Cause" in posted_discord[0][1]
    sns.publish.assert_called_once()


def test_orchestrator_down_to_down_suppresses_within_4_hours(monkeypatch):
    monkeypatch.setattr(
        orchestrator_mod.urllib.request,
        "urlopen",
        lambda req, timeout=5.0: _FakeHTTPResponse("<html>down</html>", status=502, content_type="text/html"),
    )
    recent_alert = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=30)).isoformat()
    ssm = _ssm_get_returns(
        {"status": "DOWN", "last_change_utc": recent_alert, "last_alert_utc": recent_alert}
    )
    ls = _make_fake_lightsail("running")
    bedrock = MagicMock()
    sns = MagicMock()

    out = orchestrator_mod.lambda_handler(
        {}, None, ssm_client=ssm, lightsail_client=ls, bedrock_runtime=bedrock, sns_client=sns
    )
    assert out["action"] == "suppressed"
    bedrock.converse.assert_not_called()
    ssm.put_parameter.assert_not_called()
    sns.publish.assert_not_called()


def test_orchestrator_down_to_down_re_alerts_after_4_hours(monkeypatch):
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:us-east-2:123456789012:tradeone-watchdog-alerts")
    monkeypatch.setattr(
        orchestrator_mod.urllib.request,
        "urlopen",
        lambda req, timeout=5.0: _FakeHTTPResponse('{"status": "degraded"}', status=503),
    )
    five_hours_ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).isoformat()
    ssm = _ssm_get_returns(
        {"status": "DOWN", "last_change_utc": five_hours_ago, "last_alert_utc": five_hours_ago}
    )
    ls = _make_fake_lightsail("running")
    bedrock = MagicMock()
    bedrock.converse.return_value = {
        "stopReason": "end_turn",
        "output": {"message": {"role": "assistant", "content": [{"text": "**Root Cause:** Still down."}]}},
    }
    sns = MagicMock()

    out = orchestrator_mod.lambda_handler(
        {}, None, ssm_client=ssm, lightsail_client=ls, bedrock_runtime=bedrock, sns_client=sns
    )
    assert out["action"] == "reminder"
    bedrock.converse.assert_called_once()
    sns.publish.assert_called_once()
    assert "[REMINDER" in sns.publish.call_args.kwargs["Subject"]


def test_orchestrator_down_to_up_sends_single_resolved_alert(monkeypatch):
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:us-east-2:123456789012:tradeone-watchdog-alerts")
    monkeypatch.setattr(
        orchestrator_mod.urllib.request,
        "urlopen",
        lambda req, timeout=5.0: _FakeHTTPResponse('{"status": "healthy", "components": {}}', status=200),
    )
    down_at = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=12)).isoformat()
    ssm = _ssm_get_returns({"status": "DOWN", "last_change_utc": down_at, "last_alert_utc": down_at})
    ls = _make_fake_lightsail("running")
    bedrock = MagicMock()
    sns = MagicMock()

    out = orchestrator_mod.lambda_handler(
        {}, None, ssm_client=ssm, lightsail_client=ls, bedrock_runtime=bedrock, sns_client=sns
    )
    assert out["action"] == "resolved"
    bedrock.converse.assert_not_called()
    ssm.put_parameter.assert_called_once()
    written_state = json.loads(ssm.put_parameter.call_args.kwargs["Value"])
    assert written_state["status"] == "UP"
    sns.publish.assert_called_once()
    assert "[RESOLVED]" in sns.publish.call_args.kwargs["Subject"]


def test_orchestrator_falls_back_from_bedrock_agent_validation_error_to_converse(monkeypatch):
    monkeypatch.setenv("BEDROCK_AGENT_ID", "AGENT123")
    monkeypatch.setenv("BEDROCK_AGENT_ALIAS_ID", "ALIAS123")
    monkeypatch.setattr(
        orchestrator_mod.urllib.request,
        "urlopen",
        lambda req, timeout=5.0: _FakeHTTPResponse('{"status": "degraded"}', status=503),
    )

    ssm = MagicMock()
    ssm.get_parameter.side_effect = ClientError(
        {"Error": {"Code": "ParameterNotFound", "Message": "not found"}}, "GetParameter"
    )
    ls = _make_fake_lightsail("running")
    agent_rt = MagicMock()
    agent_rt.invoke_agent.side_effect = ClientError(
        {"Error": {"Code": "ValidationException", "Message": "unsupported model"}}, "InvokeAgent"
    )
    bedrock = MagicMock()
    bedrock.converse.return_value = {
        "stopReason": "end_turn",
        "output": {
            "message": {
                "role": "assistant",
                "content": [{"text": "**Root Cause:** Test fallback worked."}],
            }
        },
    }

    out = orchestrator_mod.lambda_handler(
        {},
        None,
        ssm_client=ssm,
        lightsail_client=ls,
        bedrock_runtime=bedrock,
        agent_runtime=agent_rt,
    )
    assert out["action"] == "incident_alert"
    assert out["triage_mode"] == "bedrock-converse-fallback"
    agent_rt.invoke_agent.assert_called_once()
    bedrock.converse.assert_called_once()
