output "lightsail_instance_name" {
  description = "Name of the provisioned Lightsail instance"
  value       = aws_lightsail_instance.tradeone.name
}

output "static_ip" {
  description = "Static public IPv4 address attached to the Lightsail instance"
  value       = aws_lightsail_static_ip.tradeone.ip_address
}

output "live_url" {
  description = "Automatic HTTPS sslip.io URL served by Caddy"
  value       = "https://${replace(aws_lightsail_static_ip.tradeone.ip_address, ".", "-")}.sslip.io"
}

output "cloudwatch_log_group_name" {
  description = "CloudWatch Log Group receiving Docker awslogs container streams"
  value       = aws_cloudwatch_log_group.tradeone_prod.name
}

output "lightsail_runtime_iam_user" {
  description = "Least-privilege IAM runtime user for Lightsail ECR pulls and CloudWatch Logs"
  value       = aws_iam_user.lightsail_runtime.name
}

output "lightsail_runtime_access_key_id" {
  description = "Access key ID for tradeone-lightsail-runtime (store in /opt/tradeone/.env and dockerd awslogs.conf)"
  value       = aws_iam_access_key.lightsail_runtime.id
  sensitive   = true
}

output "lightsail_runtime_secret_access_key" {
  description = "Secret access key for tradeone-lightsail-runtime (store in /opt/tradeone/.env and dockerd awslogs.conf)"
  value       = aws_iam_access_key.lightsail_runtime.secret
  sensitive   = true
}
