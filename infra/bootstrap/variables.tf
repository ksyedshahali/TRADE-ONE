variable "aws_region" {
  description = "AWS region locked to your Blank Canvas project"
  type        = string
  default     = "us-east-2"
}

variable "github_repo" {
  description = "GitHub repository allowed to assume OIDC roles (owner/repo)"
  type        = string
  default     = "ksyedshahali/trade-one"
}

variable "github_environment" {
  description = "Protected GitHub Environment required for terraform apply/destroy"
  type        = string
  default     = "aws-ephemeral"
}

variable "ecr_repositories" {
  description = "Trade One microservices that need ECR container repositories"
  type        = list(string)
  default = [
    "frontend",
    "gateway",
    "auth",
    "market-data",
    "engine",
    "broker",
    "ledger",
    "ai-assistant"
  ]
}
