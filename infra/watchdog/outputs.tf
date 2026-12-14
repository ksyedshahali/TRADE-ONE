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
