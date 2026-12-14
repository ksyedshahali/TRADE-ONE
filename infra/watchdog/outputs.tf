output "cloudwatch_log_group_names" {
  description = "CloudWatch Log Group names provisioned for Trade One v5 app containers"
  value       = { for k, lg in aws_cloudwatch_log_group.app_services : k => lg.name }
}

output "lightsail_logs_iam_user" {
  description = "Least-privilege IAM user for Docker awslogs on Lightsail"
  value       = aws_iam_user.lightsail_logs.name
}

output "lightsail_logs_access_key_id" {
  description = "Access key ID for tradeone-lightsail-logs (pass to setup_lightsail_awslogs.sh)"
  value       = aws_iam_access_key.lightsail_logs.id
  sensitive   = true
}

output "lightsail_logs_secret_access_key" {
  description = "Secret access key for tradeone-lightsail-logs (pass to setup_lightsail_awslogs.sh)"
  value       = aws_iam_access_key.lightsail_logs.secret
  sensitive   = true
}

output "watchdog_lambda_arns" {
  description = "ARNs of the four Stage 3/4 Monitor Ops Lambda functions"
  value = {
    fetch_health  = aws_lambda_function.fetch_health.arn
    fetch_metrics = aws_lambda_function.fetch_metrics.arn
    fetch_logs    = aws_lambda_function.fetch_logs.arn
    orchestrator  = aws_lambda_function.orchestrator.arn
  }
}

output "watchdog_ssm_state_parameter" {
  description = "SSM Parameter Store name tracking incident deduplication state"
  value       = aws_ssm_parameter.watchdog_state.name
}

output "watchdog_scheduler_arn" {
  description = "EventBridge Scheduler ARN running the watchdog orchestrator every 5 minutes"
  value       = aws_scheduler_schedule.watchdog.arn
}

output "watchdog_sns_topic_arn" {
  description = "SNS Topic ARN for email incident notifications (null when alert_email is unset)"
  value       = var.alert_email != "" ? aws_sns_topic.watchdog_alerts[0].arn : null
}

output "watchdog_bedrock_agent_id" {
  description = "Optional Bedrock Agent ID (null when enable_bedrock_agent is false)"
  value       = var.enable_bedrock_agent ? aws_bedrockagent_agent.watchdog[0].agent_id : null
}

output "watchdog_bedrock_agent_alias_id" {
  description = "Optional Bedrock Agent Alias ID (null when enable_bedrock_agent is false)"
  value       = var.enable_bedrock_agent ? aws_bedrockagent_agent_alias.watchdog[0].agent_alias_id : null
}
