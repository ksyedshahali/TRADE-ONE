output "aws_region" {
  description = "AWS region for the live stack"
  value       = var.aws_region
}

output "cluster_name" {
  description = "EKS cluster name"
  value       = module.eks.cluster_name
}

output "cluster_endpoint" {
  description = "EKS Kubernetes API server endpoint"
  value       = module.eks.cluster_endpoint
}

output "vpc_id" {
  description = "VPC ID created by modules/vpc"
  value       = module.vpc.vpc_id
}

output "public_subnet_ids" {
  description = "Public subnet IDs (ALB and NAT Gateway)"
  value       = module.vpc.public_subnet_ids
}

output "private_subnet_ids" {
  description = "Private subnet IDs (EKS worker nodes)"
  value       = module.vpc.private_subnet_ids
}

output "app_secret_name" {
  description = "AWS Secrets Manager secret name for Trade One"
  value       = module.secrets.app_secret_name
}

output "eso_role_arn" {
  description = "IAM Role ARN used by External Secrets Operator via EKS Pod Identity"
  value       = module.secrets.eso_role_arn
}

output "argocd_port_forward_command" {
  description = "Command to access Argo CD UI privately without a second Load Balancer"
  value       = module.argocd.port_forward_command
}

output "premarket_lambda_function_name" {
  description = "Name of the Pre-Market Lambda function"
  value       = module.premarket_lambda.lambda_function_name
}

output "premarket_lambda_log_group" {
  description = "CloudWatch Log Group for Pre-Market Lambda logs"
  value       = module.premarket_lambda.lambda_log_group_name
}

output "premarket_lambda_invoke_command" {
  description = "Manual dry-run invoke command for Stage 5 Step 15"
  value       = "aws lambda invoke --region ${var.aws_region} --function-name ${module.premarket_lambda.lambda_function_name} response.json"
}

output "update_kubeconfig_command" {
  description = "Command to configure local kubectl for Trade One EKS"
  value       = "aws eks update-kubeconfig --region ${var.aws_region} --name ${module.eks.cluster_name}"
}

