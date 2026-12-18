locals {
  watchdog_account_id = data.aws_caller_identity.current.account_id
  app_log_group_arns  = [for lg in values(aws_cloudwatch_log_group.app_services) : lg.arn]
  app_log_stream_arns = [for lg in values(aws_cloudwatch_log_group.app_services) : "${lg.arn}:*"]
  lambda_assume_role_doc = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "lambda.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })
}

# 1. fetch_health Lambda Role (Lightsail read + own Lambda logs)
resource "aws_iam_role" "lambda_fetch_health" {
  name               = "tradeone-watchdog-fetch-health-role"
  assume_role_policy = local.lambda_assume_role_doc
}

resource "aws_iam_role_policy" "lambda_fetch_health" {
  name = "tradeone-watchdog-fetch-health-policy"
  role = aws_iam_role.lambda_fetch_health.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "OwnLambdaLogs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "${aws_cloudwatch_log_group.lambda_fetch_health.arn}:*"
      },
      {
        Sid    = "LightsailReadHealth"
        Effect = "Allow"
        Action = [
          "lightsail:GetInstance",
          "lightsail:GetInstanceMetricData",
        ]
        Resource = "*"
      },
      {
        Sid      = "ReadHealthTokenSSM"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:aws:ssm:${var.aws_region}:${local.watchdog_account_id}:parameter/${trimprefix(var.health_check_token_ssm_param, "/")}"
      },
    ]
  })
}

# 2. fetch_metrics Lambda Role (HTTP Prometheus query only + own Lambda logs)
resource "aws_iam_role" "lambda_fetch_metrics" {
  name               = "tradeone-watchdog-fetch-metrics-role"
  assume_role_policy = local.lambda_assume_role_doc
}

resource "aws_iam_role_policy" "lambda_fetch_metrics" {
  name = "tradeone-watchdog-fetch-metrics-policy"
  role = aws_iam_role.lambda_fetch_metrics.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "OwnLambdaLogs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "${aws_cloudwatch_log_group.lambda_fetch_metrics.arn}:*"
      },
    ]
  })
}

# 3. fetch_logs Lambda Role (Read-only FilterLogEvents strictly on /tradeone/v5/* + own logs)
resource "aws_iam_role" "lambda_fetch_logs" {
  name               = "tradeone-watchdog-fetch-logs-role"
  assume_role_policy = local.lambda_assume_role_doc
}

resource "aws_iam_role_policy" "lambda_fetch_logs" {
  name = "tradeone-watchdog-fetch-logs-policy"
  role = aws_iam_role.lambda_fetch_logs.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "OwnLambdaLogs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "${aws_cloudwatch_log_group.lambda_fetch_logs.arn}:*"
      },
      {
        Sid      = "ReadAppLogGroups"
        Effect   = "Allow"
        Action   = ["logs:FilterLogEvents"]
        Resource = concat(local.app_log_group_arns, local.app_log_stream_arns)
      },
      {
        Sid      = "ReadHealthTokenSSM"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:aws:ssm:${var.aws_region}:${local.watchdog_account_id}:parameter/${trimprefix(var.health_check_token_ssm_param, "/")}"
      },
    ]
  })
}

# 4. orchestrator Lambda Role (SSM state, Lightsail instance check, invoke 3 tools, Bedrock, SNS)
resource "aws_iam_role" "lambda_orchestrator" {
  name               = "tradeone-watchdog-orchestrator-role"
  assume_role_policy = local.lambda_assume_role_doc
}

resource "aws_iam_role_policy" "lambda_orchestrator" {
  name = "tradeone-watchdog-orchestrator-policy"
  role = aws_iam_role.lambda_orchestrator.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [
        {
          Sid    = "OwnLambdaLogs"
          Effect = "Allow"
          Action = [
            "logs:CreateLogStream",
            "logs:PutLogEvents",
          ]
          Resource = "${aws_cloudwatch_log_group.lambda_orchestrator.arn}:*"
        },
        {
          Sid      = "LightsailInstanceState"
          Effect   = "Allow"
          Action   = ["lightsail:GetInstance"]
          Resource = "*"
        },
        {
          Sid    = "WatchdogStateSSM"
          Effect = "Allow"
          Action = [
            "ssm:GetParameter",
            "ssm:PutParameter",
          ]
          Resource = aws_ssm_parameter.watchdog_state.arn
        },
        {
          Sid      = "ReadHealthTokenSSM"
          Effect   = "Allow"
          Action   = ["ssm:GetParameter"]
          Resource = "arn:aws:ssm:${var.aws_region}:${local.watchdog_account_id}:parameter/${trimprefix(var.health_check_token_ssm_param, "/")}"
        },
        {
          Sid    = "InvokeToolLambdas"
          Effect = "Allow"
          Action = ["lambda:InvokeFunction"]
          Resource = [
            aws_lambda_function.fetch_health.arn,
            aws_lambda_function.fetch_metrics.arn,
            aws_lambda_function.fetch_logs.arn,
          ]
        },
        {
          Sid    = "BedrockConverseModel"
          Effect = "Allow"
          Action = [
            "bedrock:InvokeModel",
            "bedrock:InvokeModelWithResponseStream",
          ]
          Resource = [
            "arn:aws:bedrock:${var.aws_region}::foundation-model/${trimprefix(var.bedrock_model_id, "us.")}",
            "arn:aws:bedrock:*::foundation-model/${trimprefix(var.bedrock_model_id, "us.")}",
            "arn:aws:bedrock:${var.aws_region}:${local.watchdog_account_id}:inference-profile/*",
          ]
        },
      ],
      var.enable_bedrock_agent ? [
        {
          Sid      = "InvokeOptionalBedrockAgent"
          Effect   = "Allow"
          Action   = ["bedrock:InvokeAgent"]
          Resource = aws_bedrockagent_agent_alias.watchdog[0].agent_alias_arn
        }
      ] : [],
      var.alert_email != "" ? [
        {
          Sid      = "PublishWatchdogAlertsSNS"
          Effect   = "Allow"
          Action   = ["sns:Publish"]
          Resource = aws_sns_topic.watchdog_alerts[0].arn
        }
      ] : []
    )
  })
}

# 5. EventBridge Scheduler execution role (invokes orchestrator only)
resource "aws_iam_role" "watchdog_scheduler" {
  name = "tradeone-watchdog-scheduler-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "scheduler.amazonaws.com" }
        Action    = "sts:AssumeRole"
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = local.watchdog_account_id
          }
        }
      }
    ]
  })
}

resource "aws_iam_role_policy" "watchdog_scheduler" {
  name = "tradeone-watchdog-scheduler-policy"
  role = aws_iam_role.watchdog_scheduler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "InvokeOrchestratorOnly"
        Effect   = "Allow"
        Action   = ["lambda:InvokeFunction"]
        Resource = aws_lambda_function.orchestrator.arn
      }
    ]
  })
}

# 6. Optional Bedrock Agent service role (created only when enable_bedrock_agent = true)
resource "aws_iam_role" "bedrock_agent" {
  count = var.enable_bedrock_agent ? 1 : 0
  name  = "tradeone-watchdog-bedrock-agent-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "bedrock.amazonaws.com" }
        Action    = "sts:AssumeRole"
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = local.watchdog_account_id
          }
        }
      }
    ]
  })
}

resource "aws_iam_role_policy" "bedrock_agent" {
  count = var.enable_bedrock_agent ? 1 : 0
  name  = "tradeone-watchdog-bedrock-agent-policy"
  role  = aws_iam_role.bedrock_agent[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "BedrockAgentInvokeModel"
        Effect = "Allow"
        Action = [
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream",
        ]
        Resource = [
          "arn:aws:bedrock:${var.aws_region}::foundation-model/${var.bedrock_agent_model_id}",
          "arn:aws:bedrock:*::foundation-model/${var.bedrock_agent_model_id}",
          "arn:aws:bedrock:${var.aws_region}:${local.watchdog_account_id}:inference-profile/*",
        ]
      },
      {
        Sid    = "BedrockAgentInvokeToolLambdas"
        Effect = "Allow"
        Action = ["lambda:InvokeFunction"]
        Resource = [
          aws_lambda_function.fetch_health.arn,
          aws_lambda_function.fetch_metrics.arn,
          aws_lambda_function.fetch_logs.arn,
        ]
      }
    ]
  })
}
