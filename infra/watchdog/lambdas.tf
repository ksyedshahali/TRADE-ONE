data "archive_file" "fetch_health" {
  type        = "zip"
  source_dir  = "${path.module}/lambdas/fetch_health"
  output_path = "${path.module}/.build/fetch_health.zip"
}

data "archive_file" "fetch_metrics" {
  type        = "zip"
  source_dir  = "${path.module}/lambdas/fetch_metrics"
  output_path = "${path.module}/.build/fetch_metrics.zip"
}

data "archive_file" "fetch_logs" {
  type        = "zip"
  source_dir  = "${path.module}/lambdas/fetch_logs"
  output_path = "${path.module}/.build/fetch_logs.zip"
}

data "archive_file" "orchestrator" {
  type        = "zip"
  source_dir  = "${path.module}/lambdas/orchestrator"
  output_path = "${path.module}/.build/orchestrator.zip"
}

resource "aws_cloudwatch_log_group" "lambda_fetch_health" {
  name              = "/aws/lambda/tradeone-watchdog-fetch-health"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "lambda_fetch_metrics" {
  name              = "/aws/lambda/tradeone-watchdog-fetch-metrics"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "lambda_fetch_logs" {
  name              = "/aws/lambda/tradeone-watchdog-fetch-logs"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "lambda_orchestrator" {
  name              = "/aws/lambda/tradeone-watchdog-orchestrator"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "fetch_health" {
  function_name    = "tradeone-watchdog-fetch-health"
  description      = "Checks gateway deep health JSON endpoint and Lightsail instance metrics"
  role             = aws_iam_role.lambda_fetch_health.arn
  runtime          = "python3.12"
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.fetch_health.output_path
  source_code_hash = data.archive_file.fetch_health.output_base64sha256
  timeout          = 15
  memory_size      = 128

  environment {
    variables = {
      DOMAIN_NAME              = var.domain_name
      HEALTH_CHECK_PATH        = var.health_check_path
      HEALTH_CHECK_TOKEN_PARAM = var.health_check_token_ssm_param
      LIGHTSAIL_INSTANCE_NAME  = var.lightsail_instance_name
      LIGHTSAIL_REGION         = var.aws_region
    }
  }

  depends_on = [aws_cloudwatch_log_group.lambda_fetch_health]
}

resource "aws_lambda_function" "fetch_metrics" {
  function_name    = "tradeone-watchdog-fetch-metrics"
  description      = "Queries Prometheus PromQL metrics with fast unavailable fallback"
  role             = aws_iam_role.lambda_fetch_metrics.arn
  runtime          = "python3.12"
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.fetch_metrics.output_path
  source_code_hash = data.archive_file.fetch_metrics.output_base64sha256
  timeout          = 10
  memory_size      = 128

  environment {
    variables = {
      PROMETHEUS_URL         = var.prometheus_url
      PROMETHEUS_AUTH_HEADER = var.prometheus_auth_header
    }
  }

  depends_on = [aws_cloudwatch_log_group.lambda_fetch_metrics]
}

resource "aws_lambda_function" "fetch_logs" {
  function_name    = "tradeone-watchdog-fetch-logs"
  description      = "Queries redacted ERROR/Exception logs across /tradeone/v5/* CloudWatch groups"
  role             = aws_iam_role.lambda_fetch_logs.arn
  runtime          = "python3.12"
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.fetch_logs.output_path
  source_code_hash = data.archive_file.fetch_logs.output_base64sha256
  timeout          = 15
  memory_size      = 128

  environment {
    variables = {
      LOG_GROUPS               = join(",", values(aws_cloudwatch_log_group.app_services)[*].name)
      LOG_LOOKBACK_MINUTES     = "15"
      LOG_MAX_LINES            = "20"
      LOG_FILTER_PATTERN       = "?ERROR ?Exception ?Traceback ?CRITICAL"
      HEALTH_CHECK_TOKEN_PARAM = var.health_check_token_ssm_param
      PROMETHEUS_AUTH_HEADER   = var.prometheus_auth_header
    }
  }

  depends_on = [aws_cloudwatch_log_group.lambda_fetch_logs]
}

resource "aws_lambda_function" "orchestrator" {
  function_name    = "tradeone-watchdog-orchestrator"
  description      = "Scheduled 5m synthetic watchdog with SSM dedup and Bedrock triage"
  role             = aws_iam_role.lambda_orchestrator.arn
  runtime          = "python3.12"
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.orchestrator.output_path
  source_code_hash = data.archive_file.orchestrator.output_base64sha256
  timeout          = 60
  memory_size      = 256

  environment {
    variables = {
      DOMAIN_NAME                 = var.domain_name
      HEALTH_CHECK_PATH           = var.health_check_path
      HEALTH_CHECK_TOKEN_PARAM    = var.health_check_token_ssm_param
      LIGHTSAIL_INSTANCE_NAME     = var.lightsail_instance_name
      SSM_STATE_PARAM             = aws_ssm_parameter.watchdog_state.name
      BEDROCK_MODEL_ID            = var.bedrock_model_id
      BEDROCK_AGENT_ID            = var.enable_bedrock_agent ? aws_bedrockagent_agent.watchdog[0].agent_id : ""
      BEDROCK_AGENT_ALIAS_ID      = var.enable_bedrock_agent ? aws_bedrockagent_agent_alias.watchdog[0].agent_alias_id : ""
      FETCH_HEALTH_FUNCTION_NAME  = aws_lambda_function.fetch_health.function_name
      FETCH_METRICS_FUNCTION_NAME = aws_lambda_function.fetch_metrics.function_name
      FETCH_LOGS_FUNCTION_NAME    = aws_lambda_function.fetch_logs.function_name
      DISCORD_WEBHOOK_URL         = var.discord_webhook_url
      SNS_TOPIC_ARN               = var.alert_email != "" ? aws_sns_topic.watchdog_alerts[0].arn : ""
      ALERT_REMINDER_HOURS        = tostring(var.alert_reminder_hours)
    }
  }

  depends_on = [aws_cloudwatch_log_group.lambda_orchestrator]
}
