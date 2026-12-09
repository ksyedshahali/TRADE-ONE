output "lambda_function_name" {
  description = "Name of the Pre-Market Lambda function"
  value       = aws_lambda_function.premarket.function_name
}

output "lambda_log_group_name" {
  description = "CloudWatch Log Group for Pre-Market Lambda execution logs"
  value       = aws_cloudwatch_log_group.lambda.name
}

output "schedule_name" {
  description = "Name of the EventBridge Scheduler cron rule"
  value       = aws_scheduler_schedule.premarket.name
}
