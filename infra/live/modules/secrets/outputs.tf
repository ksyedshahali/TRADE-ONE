output "app_secret_arn" {
  description = "ARN of the Trade One AWS Secrets Manager secret (passed to modules/premarket_lambda)"
  value       = aws_secretsmanager_secret.app.arn
}

output "app_secret_name" {
  description = "Name of the Trade One AWS Secrets Manager secret"
  value       = aws_secretsmanager_secret.app.name
}

output "eso_role_arn" {
  description = "IAM Role ARN bound to External Secrets Operator via EKS Pod Identity"
  value       = aws_iam_role.eso.arn
}
