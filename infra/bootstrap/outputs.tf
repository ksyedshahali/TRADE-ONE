output "tfstate_bucket_name" {
  description = "S3 bucket storing remote Terraform state for infra/live"
  value       = aws_s3_bucket.tfstate.bucket
}

output "github_oidc_provider_arn" {
  description = "GitHub OIDC identity provider ARN"
  value       = aws_iam_openid_connect_provider.github.arn
}

output "role_arn_ecr_push" {
  description = "IAM Role ARN for GitHub Actions -> ECR image pushes"
  value       = aws_iam_role.ecr_push.arn
}

output "role_arn_tf_plan" {
  description = "IAM Role ARN for GitHub Actions -> Terraform PR plans"
  value       = aws_iam_role.tf_plan.arn
}

output "role_arn_tf_apply" {
  description = "IAM Role ARN for GitHub Actions -> gated Terraform apply/destroy"
  value       = aws_iam_role.tf_apply.arn
}

output "ecr_repository_urls" {
  description = "ECR repository URLs for all 8 Trade One microservices"
  value       = { for k, v in aws_ecr_repository.services : k => v.repository_url }
}
