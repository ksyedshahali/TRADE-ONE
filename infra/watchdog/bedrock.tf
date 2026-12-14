resource "aws_bedrockagent_agent" "watchdog" {
  count = var.enable_bedrock_agent ? 1 : 0

  agent_name                  = "tradeone-watchdog-agent"
  agent_resource_role_arn     = aws_iam_role.bedrock_agent[0].arn
  description                 = "Optional Bedrock Agent for Trade One v5 incident triage"
  foundation_model            = var.bedrock_agent_model_id
  idle_session_ttl_in_seconds = 300
  prepare_agent               = true

  instruction = <<-EOT
    You are an expert SRE investigating a production outage for Trade One v5 running on AWS Lightsail (Ubuntu-1) with Caddy, FastAPI services, Postgres, and Redis. Always call the fetch_health, fetch_metrics, and fetch_logs tools before concluding, then respond concisely with four headings: Root Cause, Evidence, Exact SSH Fix, and Prevention.
  EOT
}

resource "aws_bedrockagent_agent_action_group" "fetch_health" {
  count = var.enable_bedrock_agent ? 1 : 0

  action_group_name          = "fetch_health"
  agent_id                   = aws_bedrockagent_agent.watchdog[0].agent_id
  agent_version              = "DRAFT"
  description                = "Check live gateway deep health JSON and Lightsail instance metrics"
  action_group_state         = "ENABLED"
  prepare_agent              = false
  skip_resource_in_use_check = true

  action_group_executor {
    lambda = aws_lambda_function.fetch_health.arn
  }

  api_schema {
    payload = jsonencode({
      openapi = "3.0.0"
      info = {
        title   = "TradeOne Fetch Health Tool"
        version = "1.0.0"
      }
      paths = {
        "/fetch-health" = {
          post = {
            operationId = "fetchHealth"
            description = "Checks /api/health/deep JSON and Lightsail instance state/metrics"
            requestBody = {
              required = false
              content = {
                "application/json" = {
                  schema = {
                    type = "object"
                    properties = {
                      lookback_minutes = {
                        type        = "integer"
                        description = "Lightsail metric lookback window in minutes (default 15)"
                      }
                    }
                  }
                }
              }
            }
            responses = {
              "200" = {
                description = "Gateway deep health JSON and Lightsail metrics"
              }
            }
          }
        }
      }
    })
  }

  depends_on = [aws_lambda_permission.bedrock_fetch_health]
}

resource "aws_bedrockagent_agent_action_group" "fetch_metrics" {
  count = var.enable_bedrock_agent ? 1 : 0

  action_group_name          = "fetch_metrics"
  agent_id                   = aws_bedrockagent_agent.watchdog[0].agent_id
  agent_version              = "DRAFT"
  description                = "Query Prometheus metrics (up, 5xx rate, p95 latency, backtests, cache)"
  action_group_state         = "ENABLED"
  prepare_agent              = false
  skip_resource_in_use_check = true

  action_group_executor {
    lambda = aws_lambda_function.fetch_metrics.arn
  }

  api_schema {
    payload = jsonencode({
      openapi = "3.0.0"
      info = {
        title   = "TradeOne Fetch Metrics Tool"
        version = "1.0.0"
      }
      paths = {
        "/fetch-metrics" = {
          post = {
            operationId = "fetchMetrics"
            description = "Queries Prometheus PromQL telemetry or returns available=false cleanly"
            requestBody = {
              required = false
              content = {
                "application/json" = {
                  schema = {
                    type       = "object"
                    properties = {}
                  }
                }
              }
            }
            responses = {
              "200" = {
                description = "Prometheus metric snapshot"
              }
            }
          }
        }
      }
    })
  }

  depends_on = [aws_lambda_permission.bedrock_fetch_metrics]
}

resource "aws_bedrockagent_agent_action_group" "fetch_logs" {
  count = var.enable_bedrock_agent ? 1 : 0

  action_group_name          = "fetch_logs"
  agent_id                   = aws_bedrockagent_agent.watchdog[0].agent_id
  agent_version              = "DRAFT"
  description                = "Query recent redacted error logs from /tradeone/v5/* CloudWatch log groups"
  action_group_state         = "ENABLED"
  prepare_agent              = true
  skip_resource_in_use_check = true

  action_group_executor {
    lambda = aws_lambda_function.fetch_logs.arn
  }

  api_schema {
    payload = jsonencode({
      openapi = "3.0.0"
      info = {
        title   = "TradeOne Fetch Logs Tool"
        version = "1.0.0"
      }
      paths = {
        "/fetch-logs" = {
          post = {
            operationId = "fetchLogs"
            description = "Returns up to 45 redacted ERROR/Exception lines across app containers"
            requestBody = {
              required = false
              content = {
                "application/json" = {
                  schema = {
                    type = "object"
                    properties = {
                      lookback_minutes = {
                        type        = "integer"
                        description = "Minutes of log history to inspect (default 15)"
                      }
                    }
                  }
                }
              }
            }
            responses = {
              "200" = {
                description = "Redacted error log lines"
              }
            }
          }
        }
      }
    })
  }

  depends_on = [
    aws_lambda_permission.bedrock_fetch_logs,
    aws_bedrockagent_agent_action_group.fetch_health,
    aws_bedrockagent_agent_action_group.fetch_metrics,
  ]
}

resource "aws_bedrockagent_agent_alias" "watchdog" {
  count = var.enable_bedrock_agent ? 1 : 0

  agent_alias_name = "live"
  agent_id         = aws_bedrockagent_agent.watchdog[0].agent_id
  description      = "Production alias for Trade One watchdog Bedrock Agent"

  depends_on = [aws_bedrockagent_agent_action_group.fetch_logs]
}

resource "aws_lambda_permission" "bedrock_fetch_health" {
  count = var.enable_bedrock_agent ? 1 : 0

  statement_id   = "AllowBedrockAgentInvokeFetchHealth"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.fetch_health.function_name
  principal      = "bedrock.amazonaws.com"
  source_account = data.aws_caller_identity.current.account_id
  source_arn     = aws_bedrockagent_agent.watchdog[0].agent_arn
}

resource "aws_lambda_permission" "bedrock_fetch_metrics" {
  count = var.enable_bedrock_agent ? 1 : 0

  statement_id   = "AllowBedrockAgentInvokeFetchMetrics"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.fetch_metrics.function_name
  principal      = "bedrock.amazonaws.com"
  source_account = data.aws_caller_identity.current.account_id
  source_arn     = aws_bedrockagent_agent.watchdog[0].agent_arn
}

resource "aws_lambda_permission" "bedrock_fetch_logs" {
  count = var.enable_bedrock_agent ? 1 : 0

  statement_id   = "AllowBedrockAgentInvokeFetchLogs"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.fetch_logs.function_name
  principal      = "bedrock.amazonaws.com"
  source_account = data.aws_caller_identity.current.account_id
  source_arn     = aws_bedrockagent_agent.watchdog[0].agent_arn
}
