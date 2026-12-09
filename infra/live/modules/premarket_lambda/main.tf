locals {
  function_name = "${var.name_prefix}-premarket-autotrader"
}

# Package Python handler into gitignored .terraform directory
data "archive_file" "lambda_zip" {
  type        = "zip"
  source_file = "${path.module}/src/handler.py"
  output_path = "${path.root}/.terraform/premarket_lambda.zip"
}

# CloudWatch Log Group with 7-day retention (FinOps guardrail)
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = 7
}

# Python 3.13 Pre-Market Auto-Trader Lambda (Always-Free Tier)
resource "aws_lambda_function" "premarket" {
  function_name    = local.function_name
  description      = "Trade One pre-market EOD scanner and dry-run AMO order submitter"
  role             = aws_iam_role.lambda.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.13"
  filename         = data.archive_file.lambda_zip.output_path
  source_code_hash = data.archive_file.lambda_zip.output_base64sha256
  timeout          = 60
  memory_size      = 256

  environment {
    variables = {
      APP_SECRET_NAME = var.app_secret_name
      EXECUTION_MODE  = "DRY_RUN"
      WATCHLIST       = var.watchlist
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.lambda,
    aws_iam_role_policy_attachment.lambda_basic_logs,
    aws_iam_role_policy_attachment.lambda_secrets
  ]
}

# EventBridge Scheduler: 8:40 AM IST Mon-Fri (03:10 UTC)
resource "aws_scheduler_schedule" "premarket" {
  name                         = "${var.name_prefix}-premarket-cron"
  group_name                   = "default"
  description                  = "Trigger Trade One pre-market dry-run Lambda at 8:40 AM IST Mon-Fri"
  schedule_expression          = var.schedule_expression
  schedule_expression_timezone = "UTC"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.premarket.arn
    role_arn = aws_iam_role.scheduler.arn

    input = jsonencode({
      source = "eventbridge-scheduler"
      mode   = "DRY_RUN"
    })
  }
}
