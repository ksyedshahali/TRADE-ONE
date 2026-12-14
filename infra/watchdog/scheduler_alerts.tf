resource "aws_ssm_parameter" "watchdog_state" {
  name        = "/tradeone/v5/watchdog/state"
  description = "Deduplication state JSON (status, last_change_utc, last_alert_utc) for Trade One watchdog"
  type        = "String"
  value = jsonencode({
    status          = "UP"
    last_change_utc = "1970-01-01T00:00:00+00:00"
    last_alert_utc  = null
  })

  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_scheduler_schedule" "watchdog" {
  name                = "tradeone-watchdog-every-5m"
  description         = "Invoke Trade One watchdog orchestrator every 5 minutes"
  schedule_expression = "rate(5 minutes)"
  state               = "ENABLED"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.orchestrator.arn
    role_arn = aws_iam_role.watchdog_scheduler.arn
  }
}

resource "aws_sns_topic" "watchdog_alerts" {
  count = var.alert_email != "" ? 1 : 0
  name  = "tradeone-watchdog-alerts"
}

resource "aws_sns_topic_subscription" "watchdog_email" {
  count     = var.alert_email != "" ? 1 : 0
  topic_arn = aws_sns_topic.watchdog_alerts[0].arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_budgets_budget" "watchdog_monthly_cost" {
  count = var.alert_email != "" ? 1 : 0

  name         = "tradeone-watchdog-monthly-cap"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    notification_type          = "ACTUAL"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    subscriber_email_addresses = [var.alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    notification_type          = "FORECASTED"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    subscriber_email_addresses = [var.alert_email]
  }
}
